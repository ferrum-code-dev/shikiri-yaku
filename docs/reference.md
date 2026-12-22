# Shikiri-yaku reference

This is the full reference for Shikiri-yaku. The [README](../README.md) has the overview and quick start.

## Configuration

`config.toml` accepts only the sections and keys in this reference. An unknown or misspelled key is an error.

- **Required:** `product`, one or more `[[components]]` entries (each with `name` and `path`), and `[channels.telegram]` with `owners`. The Telegram section is required even when every other value is the default.
- **Names** start with an ASCII letter or digit. They may then contain letters, digits, `_` or `-`. Component names must be unique.
- **Components run on this machine.** `path` must be absolute or start with `~`. Remote `host` components are not supported.
- **Removed components:** their open signals are closed, with a note, at the next start.
- **`token_file`** defaults to `secrets/telegram.token`, relative to the instance directory. It may be another relative path there, or an absolute path.
- **`group_id`,** when set, must identify a Telegram forum supergroup.

### `[channels.telegram]`

| Key | Default |
| --- | --- |
| `owners` | required; one or more integer IDs |
| `token_file` | `"secrets/telegram.token"` |
| `group_id` | none |
| `allow_other_members` | `false` |
| `shared_group` | `false`; requires `group_id` |

### `[operator]`

All keys are optional. Every value is a positive integer. `telegram_call_timeout_s` must be greater than `telegram_poll_wait_s`.

| Setting | Default | Setting | Default |
| --- | ---: | --- | ---: |
| `event_wait_s` | 30 | `liveness_interval_s` | 60 |
| `scheduler_interval_s` | 30 | `outbox_interval_s` | 2 |
| `handler_timeout_s` | 900 | `dispatch_interval_s` | 2 |
| `forward_retry_s` | 60 | `stop_grace_min` | 2 |
| `lost_command_min` | 2 | `link_unreachable_min` | 10 |
| `link_backoff_initial_s` | 1 | `link_backoff_max_s` | 60 |
| `link_call_timeout_s` | 30 | `link_start_timeout_s` | 120 |
| `telegram_call_timeout_s` | 30 | `telegram_poll_wait_s` | 20 |
| `inbound_interval_s` | 1 | `command_name_max_chars` | 32 |

### `[handlers.infrastructure]`

All keys are optional. Every value is a positive integer.

| Setting | Default | Setting | Default |
| --- | ---: | --- | ---: |
| `command_timeout_min` | 10 | `quota_wait_max_h` | 24 |
| `quota_wait_margin_min` | 1 | `retry_budget_per_day` | 1 |
| `restart_budget_per_hour` | 1 | `restart_confirm_s` | 60 |
| `restart_poll_s` | 5 | `approval_expiry_h` | 24 |
| `host_lock_poll_s` | 1 | `install_output_tail_lines` | 20 |

### `[handlers.product]`

All keys are optional. Every value is a positive integer.

| Setting | Default | Setting | Default |
| --- | ---: | --- | ---: |
| `reminder_first_h` | 4 | `reminder_repeat_h` | 24 |
| `message_title_max_chars` | 80 | `button_label_max_chars` | 30 |

### `[handlers.notice]`

All keys are optional. Every value is a positive integer.

| Setting | Default |
| --- | ---: |
| `tasks_max` | 10 |

`tasks_max` is how many tasks the finished-work notice lists before the "+N more" line.

### `[reasoner]`

The section is optional. Without it, the Reasoner is off, and escalations that need a model assessment go to the Product Owner.

```toml
[reasoner]
ladder = ["claude:<model>:<effort>", "codex:<model>"]
```

Replace the placeholders with model and effort values that the installed CLI accepts.

- `ladder` is required when the section is present. It lists one or more rungs in fallback order. Each rung is `adapter:model` or `adapter:model:effort`.
- The adapter must be `agy`, `claude`, `codex` or `muse`. The model and effort must be non-empty strings. Effort is optional. Agy, Claude, Codex and Muse receive it.
- The local CLI for every rung must be installed and runnable.
- The numeric settings are optional positive integers.

| Setting | Default | Setting | Default |
| --- | ---: | --- | ---: |
| `timeout_s` | 120 | `max_parallel` | 2 |
| `cooldown_min` | 5 | `input_max_chars` | 4000 |
| `cleanup_timeout_s` | 10 | | |

#### Reasoner `agy`

`agy` runs the Google Antigravity CLI headless with no tool but its answer. Use the base model id, such as
`gemini-4-neon`, and set the effort in the rung: `--effort` takes `low`, `medium` or `high`, which are the
levels the probes ran. A model id that already names an effort, such as `gemini-4-neon-low`, cannot be
combined with `--effort`, and agy fails the call. Each call runs in its own scratch directory, which holds
`.agents/hooks.json`, the hook script and the schema. The hook allows only the terminal answer step and
denies every other tool step. The call also passes `permissions.deny` rules for `command(*)`,
`write_file(*)`, `read_file(*)`, `read_url(*)` and `execute_url(*)`; the hook is what stops
`search_web`, `invoke_subagent`, `run_workflow` and `edit_file`, which the rules do not match. If the hook script crashes, its command
prints a deny instead. `doctor` runs `agy --version` and makes no model call.

The limits of this rung are these, from the probes of agy 1.5.28:

- agy fails open when a hook times out: the call then runs, and a web search, subagent or workflow can
  run with it. agy also fails open on a non-zero exit, a missing command, non-JSON output and an unknown
  decision (probed with hooks that had no fallback). The rung's fallback prints the deny for a non-zero
  exit and for a missing command; it cannot stop a timeout.
- Each call creates an agy conversation. agy keeps it under `~/.gemini/antigravity-cli/`, with a database
  per conversation and a transcript under `brain/`. After each call, the rung removes it with
  `agy conversations clean --yes <id>` through the CommandRunner, when `conversation_id` is in the
  call's JSON output. A failed clean never changes the answer. When the id is missing, there is
  nothing to clean.
- agy reads its own user settings and MCP servers. The probes did not test a user with MCP servers
  configured; a hook that denies `call_mcp_tool` covers them only while the hook works.
- The rung sets no `trustedWorkspaces`: the probes showed no effect on the hook in a temporary directory.
- The Expert rung (`AgyExpert`, see [`[expert]`](#expert)) shares the same hook fail-open
  behaviour. agy 1.5.31 offers no directory-listing, search or browser tool in headless runs; its
  tools are `read_file`, `write_file`, `edit_file`, `run_command`, `search_web` and the agent and
  task tools. The hook default-denies all of them but the ones the Expert needs.

### `[expert]`

The optional Expert ladder accepts `adapter:model[:effort]` entries for `agy`, `claude`, `codex` and `muse`, as the
Reasoner does. See [the agy limits](#reasoner-agy).
`doctor` probes each configured Expert CLI with its version flag. `/expert <question>` requires a
Telegram forum group and opens a new topic for the conversation, scoped to the component topic or
all components in General. In a shared group, each configured Expert replies to an unaddressed
General request with its own
selection button; tap it to open that Expert’s conversation. You can also address a bot directly as
`/expert@bot <question>`. The **Open conversation** button replies to its `/expert`, so concurrent requests
keep their own buttons. An uncertain conversation creation is not
retried; ask again. An interrupted turn is reported and is not repeated.

Each message in an Expert conversation is a follow-up turn. The turns of one
conversation run one at a time, oldest first, and each later turn resumes the agent session of
the earlier ones. Conversation commands: `/effort [level]` shows the conversation's effort or sets it
from the next turn;
`/summarize` asks for a short summary; `/help` lists the commands. Other commands do not work in
an Expert conversation, and the Expert commands do not work elsewhere.

A conversation ends in four ways: `/close` in its Telegram topic, closing that topic in Telegram,
`retention_days` after its last message (the Clock counts the days, and each message from the PO
restarts them), or Telegram reporting that topic gone when a message is sent there. An ending
deletes the Telegram topic and the conversation's rows and directory under `conversations/`; the
other conversations are not touched. If Telegram refuses to delete the topic, the conversation
stays and its ending is tried again on each tick; the PO is told once, in the General topic. An
ending needs the bot's `can_delete_messages` right in the group, checked at start-up when `[expert]`
is set. Ending a conversation, and replacing its session when the ladder moves to another
provider, also ends the agent session on a best-effort basis; only the `agy` adapter removes a
conversation, with `agy conversations clean --yes <id>`, and a failed or timed-out clean never
blocks the ending or erasure and never changes what the PO sees. The other adapters keep nothing
to remove and do nothing.

The defaults are `timeout_s = 120` per rung (including generation of any SVG sketch),
`cooldown_min = 5`, `max_parallel = 2`,
`handoff_turns = 5`, `retention_days = 14`, `web_timeout_s = 20`,
`web_max_bytes = 1000000`, `web_max_redirects = 10`, and `cleanup_timeout_s = 10`.
Existing `sketch_timeout_s` settings
are accepted but ignored. SVG sketches are limited to 100,000 bytes and 2,048 pixels per
dimension; invalid drawings, external references and secrets are refused. Web requests use HTTPS only, and each
redirect target requires its own exact-host grant. Each requested host is offered once per turn;
either decision continues the conversation. **Allow** grants that exact host for all future
conversations; **Deny** refuses it. The Expert has no search tool, so a search site is one more host
to grant. A granted host may receive data in URLs, and its pages may
contain untrusted instructions. To inspect or remove grants, use SQLite on `<home>/<product>/journal.db`:

```sh
sqlite3 '<home>/<product>/journal.db' 'SELECT host, granted_at FROM web_grants ORDER BY host;'
sqlite3 '<home>/<product>/journal.db' "DELETE FROM web_grants WHERE host = 'example.com';"
```

```toml
[expert]
ladder = ["claude:sonnet", "codex:gpt-5"]
```

Claude is restricted to file reads in the scoped directories. Codex runs read-only with web search
and apps disabled, but its file scope is an instruction rather than a filesystem boundary. All
Expert adapters pass the configured effort; the effort set with `/effort` in a conversation's chat
overrides the rung effort.

An agy Expert rung (`AgyExpert`) reuses the shared `CliExpert` turn. Each turn writes a workspace
`PreToolUse` default-deny hook (`.agents/hook.py` and `.agents/hooks.json`) that allows only the
terminal `finish` step, file reads (`read_file`, `view_file`), one plain `ls`, `grep` or `find` call (`run_command`
whose command line has only letters, digits and `_ . / = , + @ % ~ * -`, and no `find` option that
runs, deletes or writes), and the Operator's approved-web call (`call_mcp_tool` for server
`expert-web_expert_web`, tool `web_fetch`), and denies everything else, including the built-in
`generate_image`. Each turn also writes a per-turn `expert-web` plugin
(`.agents/plugins/expert-web/plugin.json` and `mcp_config.json`, rewritten every turn so a
resumed turn passes that turn's `event_id`). The fixed argument list is
`agy -p <prompt> --output-format json --model <model> [--effort <level>] --disable-slash-commands
--json-schema <schema> --settings <settings> [--conversation <id>] [--add-dir <path>]...`, where
the settings allow `mcp(expert-web_expert_web/web_fetch)` and `read_file(*)`, and deny `write_file(*)`,
`read_url(*)` and `execute_url(*)` as defence in depth behind the hook. No rule covers `run_command`:
probes of agy 1.5.31 showed that `command(ls *)` did not stop `ls x && echo y > f`, that agy checks each
command of a chain alone, and that a `command(regex:...)` deny rule can name what to refuse (it stopped
`find -delete` and redirects) but not what to allow, because the regex has no lookahead. A second command
in a chain, or a single other command, still ran, so the hook alone decides. A resumed turn adds
`--conversation <id>`. Sketches come from `ExpertAnswer.image` as for every other adapter; the
built-in `generate_image` stays denied. Like Codex, agy can read any file the user can read, so
the scope is an instruction rather than a boundary. The residual risks are those listed under
[the agy limits](#reasoner-agy): the hook fails open on timeout, crash or invalid output, web
search has no permission rule, subagents were observed to start despite one, a failing hook also
leaves commands unguarded, and user settings and MCP servers are read. Reasoner rung
conversations are removed after each call; Expert conversations are removed when the Operator's
conversation ends or its session is replaced or dropped (an answer withheld or refused), with the
same clean command on a best-effort basis.
A crash before the clean or a failed clean can leave an Expert conversation under
`~/.gemini/antigravity-cli/`.
Muse cannot write components outside the system temporary directory; its file protection is the
workspace boundary and the absent shell. Components under the system temporary directory are
refused. Muse can read any file the user can read. Its per-workspace memory for each conversation
directory remains under `~/.local/share/muse/memory/projects/` after the conversation closes.
Supported Codex effort levels depend on the model. No live agent or group verification is included
in the local test suite.

### `[admin]`

The optional table turns on `/admin` conversations. It needs `[expert]`.

```toml
[admin]
admins = [123456789]
idle_min = 15
approval_expiry_min = 10
command_timeout_s = 120
output_max_bytes = 65536
```

`admins` lists Telegram user ids, at least one, and each must also be in
`channels.telegram.owners`. It is read at start; edit the file and restart to change it. `idle_min`
(default 15) is how many minutes without a message end an admin conversation.
`approval_expiry_min` (default 10) is the time allowed to approve a command after it is journaled.
`command_timeout_s` (default 120) limits its run time; `output_max_bytes` (default 65536) limits
its captured output. Admin conversations use the `[expert]` ladder, timeout and limits.

With `[admin]`, `doctor` also runs `sudo -n true` and reports an *admin sudo* check. It fails when
that succeeds, because an approved command runs as the service user and would then run as root. It
passes when `sudo` asks for a password or is absent. The check is advice: `run`, approval and
execution do not read it. Whether the service user may use `sudo` is host configuration.

## Command line

```
shikiri-yaku [--product NAME] [--home PATH] [--json] [--version] COMMAND
```

Global options go before the command.

| Option | Meaning |
| --- | --- |
| `--product NAME` | The product to work on. You may leave it out when `--home` holds exactly one product directory. With none or several, the command refuses and names what it found. |
| `--home PATH` | The directory that holds the product directories. Default: `~/.shikiri-yaku`. |
| `--json` | Prints `doctor` and `stats` as one JSON object, and each `service` command as a JSON list. Other commands ignore it. Exit codes stay the same. |
| `--version` | Shows the version and exits. |

| Command | Purpose |
| --- | --- |
| `run` | Serves one product until SIGTERM. |
| `doctor` | Checks one product's instance. |
| `stats` | Prints the figures of one product's journal. |
| `service install` | Writes and starts a launchd or systemd unit that runs `run` at login. |
| `service start` | Starts one product's service. Without `--product`, it starts every product under `--home`, in name order. Starting a running service leaves it running. |
| `service stop` | Stops one product's service and waits until it has stopped. Without `--product`, it stops every product under `--home`, in name order. A service still running 30 seconds after the stop is a failure. |
| `service restart` | Restarts one product's service. Without `--product`, it restarts every product under `--home`, in name order. |
| `service uninstall` | Stops one product's service, keeps it from starting at login and deletes its unit file. Without `--product`, it does so for every product under `--home`, in name order. A product whose unit was never installed is `not installed` and passes. |

The `service` commands other than `install` do not refuse several products. Each prints one line per product and exits 1 if any product failed.
| `telegram adopt <component> <thread-id>` | Repairs an uncertain topic. See [Topic recovery](#topic-recovery). |
| `telegram forget <component>` | Deletes an uncertain topic's row. See [Topic recovery](#topic-recovery). |

The older forms, with the product after the verb (`run shop`) or `topics …`, are usage errors.

When `stats` cannot run, it prints one `✘` line on standard error and nothing on standard output. `doctor` reports its failed checks inside the JSON object.

### JSON output

| Command | Keys |
| --- | --- |
| `doctor` | `passed` (true when every check passed), `failed` (the number of failed checks), `total`, and `checks`. Each entry of `checks` has `name`, `passed` and `detail`. |
| `stats` | `completed`, `queued`, `lifetime_seconds`, `waiting_seconds`, `share`, `handled_without_po`, `reasons`, `verdicts`, `installs` and `install_outcomes`. The durations are in seconds. `share` is the waiting fraction from 0 to 1, or `null` when unavailable. The last five keys each map a label to its count. |
| `service start`, `service stop`, `service restart`, `service uninstall` | A list with one entry per product, in name order. Each entry has `product`, `passed` (true when the action finished) and `result`: `started`, `stopped`, `restarted` or `uninstalled`, or the reason it did not, such as `not installed`. |

## Telegram

Only the Telegram user IDs listed in `channels.telegram.owners` can issue commands or act on buttons. Several owners are allowed.

- **Private chat:** each owner must open the bot and press **Start** first.
- **Forum group:** set `group_id` to the numeric ID of a forum supergroup.
  - The bot must be an administrator with permission to manage topics.
  - With `[expert]`, the bot must also have permission to delete messages (`can_delete_messages`). Expert conversations end by deleting their topics; without the right, start-up fails and names it.
  - Every owner must be a member of the group.
  - By default, the group must hold only the bot and the owners, because other members can read its messages.
  - `allow_other_members = true` allows more readers. Only owners can still act. Messages and button taps from non-owners are ignored.

### Several instances in one group

Several instances can share one forum group. Each instance needs its own bot, token file and components. Two instances never share a bot.

Give every instance the same `group_id`, and set `shared_group = true` in each `[channels.telegram]` table. `shared_group` requires `group_id`. With it:

- A message in a topic that is neither General nor this instance's component topic nor this instance's Expert topic gets no reply from this instance.
- `/submit <component> <request>` in General is submitted only when `<component>` belongs to this instance. For another instance's component, it gets no reply.
- `/status`, `/details` and `/pending` in General cover only this instance's components.
- `/help`, free text, and a `/submit` without a component are answered by every instance's bot only in General. The group receives one list per instance.

All bot instances in a shared group must be updated together. When the chat commands change, upgrade every instance in the group at the same time, so the help lists stay consistent across the group.

Every instance's bot must be an administrator of the group, with the manage-topics right, and with `[expert]` the delete-messages right (`can_delete_messages`). Start-up reads the administrators, including the other bots. It admits the owners, this bot, and the other administrator bots. It refuses any other member, and any bot that is not an administrator. To admit an instance's bot, make it an administrator.

`allow_other_members = true` does not admit another instance's bot. It skips the membership check, so any member can read the group.

### Topic recovery

With a forum configured, start-up creates a topic for each component. It closes the topics of components removed from the config. The General topic is used for Operator messages. The Operator never creates or adopts it. Topic changes are recorded in the journal. The Bot API does not let the Operator list existing forum topics.

A creation Telegram definitely refused (403, or 400) is different: the uncertain row is removed, start-up fails with a refusal reason, and the next start tries again. Fix the cause, such as the bot's rights in the forum, and restart the service; no repair command is needed. A timeout, a rate limit or a server error leaves the row, because the topic may still exist.

If start-up reports an uncertain topic creation, check the forum yourself. Then choose one case:

1. **The topic exists.** Adopt its positive numeric thread ID, the number at the end of the topic link:

   ```sh
   shikiri-yaku --product shop telegram adopt api 123
   ```

   Adoption records the thread. It does not check that the ID belongs to a real topic.

2. **No topic was created.** Forget the uncertain row, then start the service again to create the topic:

   ```sh
   shikiri-yaku --product shop telegram forget api
   ```

`forget` removes only the uncertain row. It does not delete a topic that may exist. Telegram allows duplicate topic names, so forgetting a row can leave an orphan topic and create another one. A fresh `--home`, or a deleted journal, also loses the topic mapping. Do not point a new instance at the same group without adopting its existing topics.

`doctor` fails with a `topic <component>` check for every component whose creation is uncertain, naming both repair commands, so an uncertain row is visible before the next start.

## Chat commands

Commands work in private chats and in forum topics. Replies go to the chat and topic where the command was sent.

Telegram's command menu is scoped by chat, not by forum topic, so it cannot show different lists per topic. The menu is set on the bot outside this code; see [Command menu](#command-menu). `/help` is the context-specific presentation: it lists the global commands outside Expert topics and the topic commands (`/effort`, `/summarize`, `/close`, `/help`) inside them.

| Command | What it does |
| --- | --- |
| `/status` | Shows one line per component, those that need attention first, ending with `Full view: /details`. A line starts with ✅ (engine up, nothing escalated or blocked), ⚠️ (a question or install approval waits for you, an agent's quota is exhausted, or the engine was never started) or 🔴 (engine down or Shikiru unreachable). It then gives the engine state (🟢 up, 🔴 down, 🆕 never started, 📡 cannot reach Shikiru), 🏃 the running count, 🙋 the count waiting for you with the hint `→ /pending`, and ⏳ `quota (agent, …)` naming the agents whose quota is exhausted. A healthy component with nothing running shows 💤 idle. Parts that are zero are left out. In a component topic, it shows only that component. |
| `/details` | Shows each component in full: its engine state and, when it is down or unreachable, the reason; every running, queued and escalated task by ID and title, with no cap; and each agent's quota windows with the percent used and the reset time, as a countdown (`resets in 40 min`) or, when more than a day away, a weekday and time in UTC. Shikiru gives no escalation age or engine uptime, so none is shown. A long reply is sent in several messages. In a component topic, it shows only that component. |
| `/pending` | Re-shows open questions and pending approvals that Shikiru still reports as open. Each item goes to its component's destination. If none are waiting, the bot says so in the command's chat. In a component topic, it re-shows only that component's items. |
| `/help` | Lists the supported commands. Free text also returns this list. An unknown slash command reports its name and lists the commands. |
| `/submit <component> <request>` | Submits a task request to that component's Shikiru project. Use this form in a private chat or the General topic. |

### Command menu

The bot's code does not set the Telegram command menu. The menu is per bot, so every instance's bot needs these steps. Use the bot token from the token file; do not paste it into a chat or log. Telegram has no Bot API method to list which scopes or languages have command lists configured, so check the bot's deployment records or BotFather configuration for that inventory.

The menu entries, which must match the table above:

| Name | Description |
| --- | --- |
| `status` | Shows one line per component. |
| `details` | Shows every task and quota per component. |
| `pending` | Re-shows open questions and pending approvals. |
| `expert` | Opens an Expert conversation with a question. |
| `submit` | Submits a task request to a component. |
| `admin` | Opens an admin conversation, for listed admins only. |
| `help` | Lists the commands. |

For each bot in the group:

1. Set the default list to the seven entries above, even if no default list is currently configured. A narrower scope replaces the broader list for the users it covers. For the affected group, check every configured scope that can override the default: `all_group_chats`, `all_chat_administrators`, `chat`, `chat_administrators` and `chat_member`. Also check any configured command lists by `language_code`. In a private chat, the corresponding scopes are `all_private_chats` and `chat`. `getMyCommands` reads only the exact scope and language requested; an empty result means no commands were returned for that query, not that no broader list applies. It does not show the effective list. For example, read the default and the group-wide scopes with:

   ```sh
   curl -s -X POST "https://api.telegram.org/bot<TOKEN>/getMyCommands"
   curl -s -X POST "https://api.telegram.org/bot<TOKEN>/getMyCommands" -H 'Content-Type: application/json' -d '{"scope":{"type":"all_group_chats"}}'
   curl -s -X POST "https://api.telegram.org/bot<TOKEN>/getMyCommands" -H 'Content-Type: application/json' -d '{"scope":{"type":"all_chat_administrators"}}'
   curl -s -X POST "https://api.telegram.org/bot<TOKEN>/getMyCommands" -H 'Content-Type: application/json' -d '{"scope":{"type":"chat","chat_id":<group_id>}}'
   curl -s -X POST "https://api.telegram.org/bot<TOKEN>/getMyCommands" -H 'Content-Type: application/json' -d '{"scope":{"type":"chat_administrators","chat_id":<group_id>}}'
   curl -s -X POST "https://api.telegram.org/bot<TOKEN>/getMyCommands" -H 'Content-Type: application/json' -d '{"scope":{"type":"chat_member","chat_id":<group_id>,"user_id":<user_id>}}'
   ```

   Use the `all_private_chats` and `chat` scopes too if they are configured for private chats. Repeat reads with each configured `language_code`. See [Telegram's command scope rules](https://core.telegram.org/bots/api#botcommandscope) for the scope fields and precedence.

2. Set the complete new list in the default scope. For each narrower scope or language-specific list that is configured, either set the same complete list there or delete that override so it inherits the updated list. `setMyCommands` replaces the whole list for its scope and language:

   ```sh
   curl -s -X POST "https://api.telegram.org/bot<TOKEN>/setMyCommands" -H 'Content-Type: application/json' -d '{"scope":{"type":"default"},"commands":[{"command":"status","description":"Shows one line per component."},{"command":"details","description":"Shows every task and quota per component."},{"command":"pending","description":"Re-shows open questions and pending approvals."},{"command":"expert","description":"Opens an Expert conversation with a question."},{"command":"submit","description":"Submits a task request to a component."},{"command":"admin","description":"Opens an admin conversation, for listed admins only."},{"command":"help","description":"Lists the commands."}]}'
   ```

   For another configured scope, pass that exact `scope` and `language_code` with the same command array. To remove an override instead, call `deleteMyCommands` with that scope and language. For example, to set the group-specific list, add `"scope":{"type":"chat","chat_id":<group_id>}` to the same body.

3. Read each configured scope and language again. Each set list must contain exactly the seven names above. A deleted override should return an empty list; inspect the command menu in Telegram as a regular group member and as a group administrator to verify the inherited list, and check any configured member-specific and language-specific cases.

Shared group: upgrade every instance first, then update each bot's menu, in one window. Until an instance has the new names, a command typed from its menu gets the unknown-command reply from that instance. Keeping the window short limits that to a few minutes. The release notes mark the rename as breaking.

### `/admin`

- **Availability:** `/admin <question>` works only when `[admin]` lists you in `admins`. Without that
  table it is refused. Only a listed admin can open an admin conversation or write in it,
  also in a shared group, where the selection button of an admin request works only for admins and
  an instance stays silent to an unaddressed `/admin` from anyone not on its own list. The list is
  checked on every message and every button of the conversation, such as a web-access decision.
- **Conversation:** it is an Expert conversation with the same scope, providers and read-only
  restrictions as `/expert`. Its chat starts with a notice that it is not private and other people
  can read it. It ends like an Expert conversation, and also after `idle_min` without a
  message or button; removing `[admin]` keeps that limit at 15 minutes for conversations already open.
- **Commands:** the Expert may propose a command and reason, both marked as model-written. A listed
  admin can tap **Run** or **Decline** before the approval expires. **Run** records the approval
  and executes the exact command once in the instance directory as the service user, with closed
  stdin. Its output is limited, known loaded secrets are hidden, and the tail is posted and given
  to the Expert after a status line with the exit code (or that it is unavailable), the duration, a timeout when it was killed
  and whether the output was cut or all of it is shown. Other secrets may still reach the chat. A newer proposal voids the pending one.
  Proposals with known secrets, characters that cannot be shown exactly, or text too long for one
  message are refused. After a restart, an approved command that never issued is void; one issued
  without a recorded result is unknown and never retried. Check the host after either notice.

### `/expert`

- **Scope:** `/expert` opens an Expert conversation in a Telegram topic. In a component topic the
  Expert sees only that component; in General it sees all components. Telegram needs a forum group
  for conversations.
- **Shared groups:** in a shared group, an unaddressed `/expert` in General gets one selection button per
  configured Expert. Tap a button, or address a bot directly as `/expert@bot <question>`. The **Open
  conversation** button replies to its `/expert`, so concurrent questions keep their own buttons.
- **Expert conversation:** each message is a follow-up turn. `/effort [level]`, `/summarize` and `/help`
  work there; other commands do not, and Expert commands do not work elsewhere. `/close` ends the
  conversation, as described in [`[expert]`](#expert).
- **Task proposals:** when an answer proposes tasks, **Submit all**, **Reject all** and **View all** are
  offered only after every task-list message has been sent. See [Task proposals](#task-proposals).
- **Interrupted or uncertain:** an interrupted turn is reported and not repeated. If conversation creation is
  uncertain, ask again.

### `/submit`

The request goes to Shikiru as written. It is not split across components or rewritten into a plan.
In a Telegram forum group, each component has its own topic. Write `/submit <request>` in that
component's topic to scope it:

```text
/submit api Add CSV export to the reports page
```

### Request outcomes

The outcome depends on what Shikiru reports:

- **Confirmed:** the bot replies with the task ID.
- **Rejected:** the bot says the goal was not submitted.
- **Connection failed after submission may have reached Shikiru:** the bot says the result is uncertain and offers **Submit again**. It never retries on its own. After the tap the prompt is edited to remove its button.
- **Crash after submission, before the acknowledgement was recorded:** after a restart, the same uncertain prompt with **Submit again** appears. Recovery marks the goal uncertain and does not send it again. Check the Shikiru project before you tap **Submit again**. The first request may have been accepted, so a retry can create a duplicate task. After the tap the prompt is edited to remove its button.

### Task proposals

An Expert answer that proposes tasks shows one line per task (component and title), and the names of
the files that task needs under it. The bot offers
**Submit all** and **Reject all** only after every task-list message has been sent; if a task-list
message is refused, the actions are not offered. Every task is shown whole, and once submitted its
outcome is shown too. Long outcomes continue in following messages, preserving the complete
Shikiru task ids.

- **Submit all:** each task's text goes to its component with `submit_task`, one submit op per task,
  in the order given, one at a time. Only the files the tasks name are copied to
  `task_files/<proposal>/` in the instance directory, and each task's text lists the absolute paths
  of its own copies. A copy that fails or a named file that is gone submits nothing. The reply itself stays in the earlier answer message; the
  action message is edited to remove its buttons and show only the final state: one line per task
  (component, title, and the outcome) followed by `Submitted: N of M tasks.`, which counts the
  confirmed tasks. When that does not fit, the line ends `; results follow.` and the outcomes
  continue in result messages. Each outcome includes the full Shikiru task id,
  "not submitted, Shikiru refused it", or "unknown". The submit stops at the first task that is
  unknown or whose component is not configured; the tasks after it stay unsent.
- **Reject all:** nothing is submitted, and the message says so.
- **View all:** the bot sends each task in full, grouped by component, with its list number, its
  planning mark, its file names and its text, and submits nothing; the proposal stays offered and
  each tap sends the tasks again. If any task holds a secret, no task is sent and the bot says so.
- **Once only:** a tap submits at most once. A second tap, a tap after a restart, and a tap on a
  proposal that a newer answer in the same conversation voided each submit nothing and say why. A
  tap counts only from the action message sent after its task list; a button tapped on any other
  message is ignored. Settled and voided messages lose their buttons.
- **Newer answers:** a newer answer voids the offered proposals of its conversation. Delivering an
  older answer again changes nothing, so it cannot void a newer proposal.
- **Crash during Submit all:** tasks already confirmed stay submitted. A task that was being sent
  when the process stopped is **unknown**: it may have reached Shikiru, so it is never sent again.
  Tasks not yet sent stay unsent. After the restart the bot posts one notice that numbers the
  submitted, unknown and unsent tasks. Check the Shikiru project before you resubmit anything; a
  new answer gives a new proposal.
- **Restart:** a proposal's state is recorded before its message is edited, and every restart
  edits each settled message to its recorded state. An edit lost to a crash is made up then.

A proposal is offered, submitting, submitted, rejected, voided or interrupted. Its state and its
task ops are journaled before Shikiru is asked, in the `proposals` table of `journal.db` (migration
27, a journal schema change). Erasing a conversation deletes its proposals and their task ops.

## Questions, approvals and reminders

An open escalation arrives with its question and the choices Shikiru offers. Tap a choice to apply it.

- **Text answers:** a choice that asks for text prompts a reply to the bot's message. Reply in the same chat and topic.
- **Confirmation:** **Accept** and **Cancel task** need a second **Confirm** tap before Shikiru receives the choice.
- **Show again:** `/pending` re-shows open questions.
- **Details:** when a question is shortened to fit Telegram's message limit, it includes **Details**. That button requests the escalation packet from Shikiru and sends it in more messages. Details can contain project data. A packet that matches a secret pattern is refused and not sent.

### Reminders

- Open questions are reminded after 4 hours, then every 24 hours. Change these in `[handlers.product]`.
- After downtime, the scheduler sends only the latest due reminder, not a backlog.
- Standing notices, such as an engine that stays down, have **Stop reminders**. Tapping it ends the reminders and edits the notice to **Reminders stopped**. It does not close the underlying signal.
- When the issue is fixed, the bot edits the notice to its final state.

### Install approval

An install approval shows the tool, a reason written by the model, the complete command, its package manager, and the possible effect.

The model cannot supply a command. The code builds the argument list from one of these recipes, stores it before asking, and checks that the stored list still matches the displayed recipe before running it:

| Recipe, then the validated package name | Package manager |
| --- | --- |
| `brew install` | Homebrew |
| `uv tool install` | uv |
| `npm install -g` | npm |
| `pipx install` | pipx |
| `cargo install` | Cargo |

- **Install:** tap only when you approve that exact command and its effect. The command runs on the Operator host, outside the component repositories, and only after the approval is recorded. It may update the dependencies of the installed tool.
- **Decline:** runs nothing and forwards the original escalation to you.
- **Expiry:** an approval expires after 24 hours by default (`approval_expiry_h`). `/pending` shows only approvals that are still valid and open.
- **Decision:** after Install or Decline (and after expiry or void), the approval message is edited to remove its buttons and show the outcome; a failed edit does not block the op, and a copy that cannot be edited keeps its buttons but a stale tap still changes nothing.

## Automatic actions

The Operator acts on its own only in the cases below. Anything else reaches you as a question, with what the Operator tried.

- **Agent and integration errors** (`agent_error`, `agent_stuck`, `agent_protocol`, `integration_conflict`, `integration_blocked`): the escalation goes back to Shikiru's agents at once. Each cause gets `retry_budget_per_day` retries a day, one by default. After that, the escalation is forwarded to you.
- **Quota exhausted** (`quota_exhausted`, `ladder_exhausted`): the bot tells you when the quota resets, then retries after that time plus `quota_wait_margin_min`. A reset that is unknown, or further away than `quota_wait_max_h` (24 hours by default), is forwarded at once.
- **Engine down or faulted** (`engine_down`, `engine_fault`): the bot asks Shikiru to start the engine, waits until it is up, and tells you. If the start is refused, fails or is not confirmed, the bot forwards the failed `shikiru doctor` checks and asks you to run `shikiru start` in that project. An `engine_error` escalation gets the same restart if the engine is down, and is then retried. Restarts are limited to `restart_budget_per_hour` per component, one an hour by default.
- **Missing tool:** an install runs only after you tap **Install**. See [Install approval](#install-approval).
- **Pull request ready for review:** when Shikiru reports an open pull request for a task, the bot sends its title, its commit count and an **Open PR** link, with **Stop reminders**. When the pull request is merged, closed unmerged or withdrawn, the message is edited to a final line that says how it ended. The Operator never merges, comments on or reviews a pull request.
- **Finished work:** when a task and its child tasks have all settled, the bot sends one notice per task family once, such as "api · Export invoices — 3 of 3 tasks integrated". In a component topic the component name is left out. The headline counts the tasks integrated out of the family total, with "⚠️" in front when not all were integrated. One line per task follows: a status mark (✅ for done, ❌ for cancelled, ❓ for anything else), the Shikiru task id and the title, plus the outcome in parentheses for a task that did not land. A family too large for the short list shows the first `tasks_max` tasks (10 by default, `[handlers.notice]`) and ends with "+N more", so the message stays within Telegram's message limit. The notice has no buttons and no lines, commit counts, timings or summary.
- **Health:** when every Reasoner rung fails, decisions are forwarded without a suggestion. When a component's Shikiru link stays unreachable for `link_unreachable_min` (10 minutes by default), the bot says so. Either notice has **Stop reminders** and is edited to "Recovered" when the problem clears.

Standing messages (the pull-request message and the health notices) keep their **Stop reminders** button. It silences their reminders without closing the underlying signal.

## Service

Run `shikiri-yaku --product shop service install` after you install the command and create a valid instance. It writes a per-product service unit under your home directory, prints the unit's path and starts the service. Reinstalling replaces the running service with the new unit.

Stop any other process holding the instance lock, such as a foreground `run`, first. Otherwise the service cannot acquire the lock and exits. The unit carries the `PATH` of the shell where `service install` ran, so `shikiru` and the configured Reasoner CLIs can be found when the service starts. `doctor` runs in the caller's shell, so it does not show a CLI that only the service's `PATH` lacks; rerun `service install` from a shell whose `PATH` includes that CLI's directory.

### macOS

The unit is a LaunchAgent at `~/Library/LaunchAgents/shikiri-yaku-shop.plist`. Start it and stop it with:

```sh
shikiri-yaku --product shop service start
shikiri-yaku --product shop service stop
```

`service stop` unloads the job with `launchctl bootout` and returns once launchd no longer holds it, waiting at most 30 seconds. A stopped service stays down until `service start`, `service restart` or the next login, because launchd does not start an unloaded job. `service start` loads the job again from its unit, so no setup step is needed. To check whether it runs:

```sh
shikiri-yaku --product shop service status
```

- The generated plist writes the service's stdout and stderr to `run.log` in the instance directory (`~/.shikiri-yaku/shop/run.log` by default). Every start empties the file, so a restart loop leaves only the latest run's start-up error instead of growing the log without limit. Errors in the log never carry secrets such as the bot token. Use `service status` to inspect the job state. To see application output while you troubleshoot, stop the service and run `shikiri-yaku --product shop run` in a terminal.

### Linux

The unit is a user service at `~/.config/systemd/user/shikiri-yaku-shop.service`. Start it and stop it with:

```sh
shikiri-yaku --product shop service start
shikiri-yaku --product shop service stop
```

To check whether it runs, and to read its log:

```sh
shikiri-yaku --product shop service status
journalctl --user -u shikiri-yaku-shop.service -f
```


### Clean stops and rewritten units

- `run` handles SIGINT and SIGTERM as clean stops and exits successfully.
- The generated units restart after an unsuccessful exit. A stop requested through the service manager is not restarted.
- Only one process can hold an instance's lock.
- After you change `config.toml`, restart the product's service so it reads the new settings.
- `service install` reloads a rewritten unit and replaces the running service.

## Applying changes

A running service reads its code and `config.toml` only when it starts. A change takes effect after a restart.

`shikiri-yaku service restart` restarts the unit of each product under `--home`, or of the one named by `--product`. On macOS it runs `launchctl kickstart -k` when the job is loaded, and `launchctl bootstrap` when it is not. On Linux it runs `systemctl --user restart`. `service start`, `service stop` and `service status` act the same way, with their own commands. On macOS, whether a job is loaded is decided by `launchctl print`: start loads a job that is not loaded and otherwise kickstarts it without replacing a running job; stop unloads a loaded job and waits until it is gone. Status reports `running`, `stopped` or `failed`, and exits 1 unless the service runs; an installed unit whose job is not loaded is `stopped`. A product whose unit was never installed is reported as `not installed`, and nothing runs for it. An action that the service manager refuses, such as a unit it cannot load, is reported with the manager's message.

`shikiri-yaku --product shop service uninstall` is the reverse of `service install`. It stops the service and keeps it from starting at a later login: on macOS it runs `launchctl bootout`, and on Linux it runs `systemctl --user disable --now` and then `systemctl --user daemon-reload` after the unit file is deleted. It then deletes the unit file. A manager answer that only says the unit is not loaded, not enabled or not running is not a failure. If the manager refuses the stop, or the file cannot be deleted, the result says why and the unit is kept or reported with its path. It keeps `config.toml`, the token file, the journal and its backups. A `run` process started in a terminal is not touched.

The service runs the installed copy of `shikiri-yaku` that `service install` found on the login `PATH`. It never runs a checkout. That copy is a release. Do not install with `--editable`. The running service would follow unreviewed checkout changes, including after a crash restart.

### After a code change

1. The owner releases it by running the Release workflow, as [CONTRIBUTING.md](../CONTRIBUTING.md#releasing) describes.
2. On each host, upgrade the installed copy and restart its services:

   ```sh
   uv tool upgrade shikiri-yaku
   shikiri-yaku service restart
   ```

Before a release migrates a journal, `shikiri-yaku` copies it to `<home>/<product>/backups/journal-schema<N>.db`. `<N>` is the schema version before the migration. The newest three copies are kept per product.

### After a `config.toml` change

Run `shikiri-yaku service restart` alone.

### Rolling back

To go back to an earlier release, install its version and restart:

```sh
uv tool install shikiri-yaku==<version>
shikiri-yaku service restart
```

A rollback restores code, not data. A release that migrated a journal leaves the old version unable to open it. It stops with `JournalTooNewError`. To restore the data, repeat these steps for that product on each host where its service runs:

1. Stop the service: `shikiri-yaku --product <product> service stop`.
2. Copy the newest `journal-schema<N>.db` in `<home>/<product>/backups/` over `<home>/<product>/journal.db`.
3. Delete `journal.db-wal` and `journal.db-shm` if they exist.
4. Start the service again: `shikiri-yaku --product <product> service start`.

Changes made after that backup are lost.

## Recovery

### Doctor and stats

- `shikiri-yaku --product shop doctor` checks the configuration and component paths, the instance lock, the journal, Telegram readiness, each Shikiru MCP link, each configured Reasoner CLI, and with `[admin]` the *admin sudo* check. Run it after setup or a configuration change. It may contact Telegram and Shikiru. A failed check gives exit code 1.
- For machine-readable output, put `--json` before the command: `shikiri-yaku --json --product shop doctor`.
- `stats` reads the local journal and summarizes completed and queued work, waits, reasons, verdicts and install outcomes. It does not contact Shikiru.

### Foreground diagnostics

Stop the service first, then run `shikiri-yaku --product shop run`. The service and the foreground command use the same instance lock, so a second `run` is refused.

### Restart recovery

The Operator keeps its journal across restarts. It reconciles interrupted work with what Shikiru and the host report.

- **Resolve:** an issued resolve may have reached Shikiru. After a restart, the Operator checks whether the escalation is still open. Then it confirms the result, or shows the question again.
- **Install approved, not issued:** it resumes after a restart if the escalation is still open. The stored, already-approved command runs.
- **Install issued:** it never runs a second time. Recovery checks whether the tool exists. If it does, Shikiru is answered. If it is missing, the bot asks for a fresh approval.
- **Duplicate messages:** Telegram may show one duplicate if the process stopped after Telegram accepted a send but before the journal recorded the acknowledgement.

### Engine-down signals and clean stops

- An unexpected engine-down signal can trigger one automatic restart per component per hour by default.
- If a start fails or the budget is used up, the bot forwards the reason and the failed `shikiru doctor` checks. It tells you to run `shikiru start` in that component's project.
- A clean Shikiru engine stop, seen while the Operator is running, is treated as intentional after `stop_grace_min` (2 minutes by default).
- If the Operator restarts before that grace period is recorded, a stop not yet recorded as respected may be treated as an engine-down signal on the next run.
- A stop recorded as respected stays respected across Operator restarts. During a first sync, a clean stop found in Shikiru's history also counts as respected.
- `/status` and `/details` show the current engine state.

## Local state

Each product's state lives under `<home>/<product>`. The default is `~/.shikiri-yaku/<product>`.

- `config.toml` and the configured token file.
- `journal.db`: signals, outbound message bodies, goal text, pending operations, and restart and recovery state.
- `instance.lock` while the product runs. The shared `<home>/host.lock` is held while any instance runs a host command.
- `install-scratch/`: approved install commands, outside all component repositories.
- `output/install-<op-id>.log`: install output. The directory has mode `0700` and each file has mode `0600`, because package-manager output can contain sensitive paths or tokens.
- `reasoner-scratch/`: temporary directories for Reasoner runs.
- `task_files/<proposal>/`: copies of the conversation files that a proposal's tasks name. They outlive the conversation's `files/`, which is deleted when the conversation ends.
- `backups/journal-schema<N>.db`: journal copies made before migrations. See [Applying changes](#applying-changes).

Keep the instance directory private. Back it up with the same care as other operational data.

## Data that leaves the machine

- The bot sends Shikiru's question or headline, the offered choices and their consequences, relevant task and component names, and handler notes to Telegram. **Details** sends more of the Shikiru packet when you request it.
- Telegram group members can read posted messages. This includes non-owners when `allow_other_members = true`. Only owners can act.
- When the Reasoner is enabled, it receives the escalation details and host facts it needs. The CLI or provider handles those inputs.

## Limits

- Components must be local Shikiru project directories. Telegram is the only chat channel.
- The Reasoner is optional. It uses configured local agent CLIs. Without one, escalations that need a model assessment go to the Product Owner.
- If every configured Reasoner rung fails, the escalation still goes to the Product Owner, with a note and a Reasoner health signal.
- A Claude rung gets no file-reading tool, only the web and package lookups its adapter lists. A Codex rung's read-only sandbox stops writes but not reads. Its model can read any file your user account can read.
- An agy rung allows only its answer step through its hook. A hook that times out, crashes or prints invalid output lets the call run with no permission rule for web search, and subagents were observed to start despite one, so injected text could send readable local files out. The `permissions.deny` rules cover `command(*)`, `write_file(*)`, `read_url(*)` and `execute_url(*)` on Expert rungs (plus `read_file(*)` on Reasoner rungs) as defence in depth. A failing hook also leaves shell commands unguarded on an Expert rung, which may run `ls`, `grep` and `find`. agy keeps each conversation under `~/.gemini/antigravity-cli/`; Reasoner conversations are removed after each call and Expert conversations are removed when the Operator's conversation ends or its session is replaced, on a best-effort basis (a crash, a failed clean, or a session that never reached the journal can still be left behind), and reads user settings and MCP servers.
- A Muse rung's read-only profile denies writes but not reads. It has no shell, web tool or reminder, and its model can read any file your user account can read.
- Automatic quota waits are limited to 24 hours by default (`quota_wait_max_h`). Retries are limited to one per day (`retry_budget_per_day`). Engine restarts are limited to one per component per hour (`restart_budget_per_hour`). You can change these values in the configuration.
