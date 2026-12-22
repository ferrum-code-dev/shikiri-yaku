# Shikiri-yaku: design

This document describes what the Operator does and how it is built. Setup, configuration, chat use and recovery steps are in the [README](../README.md). Working rules for the people and agents who change the code are in [AGENTS.md](../AGENTS.md).

## Purpose

Shikiru runs the development: one engine per repository, with Leader and Implementer agents, review and integration. When it cannot continue on its own it raises an **escalation** and waits for a person. Today that person watches tmux.

Shikiri-yaku (the **Operator**) takes that seat. It watches the escalations and a few other signals of every Shikiru project of a product, sorts each one into a **category**, and hands it to the **handler** for that category. A handler either resolves the escalation itself or forwards it to the Product Owner (PO) through a chat channel (Telegram first). The PO answers with a button or a short reply, and the Operator applies the answer in Shikiru.

The first release has four handlers:

* **Product**: forwards the escalation to the PO.
* **Infrastructure**: retries, waits for quota resets, restarts engines and, after the PO approves the exact command, installs a missing tool. Whatever it cannot fix it forwards.
* **Review**: sends the PO the link of a pull request that waits for review (Shikiru's pull-request integration mode).
* **Notice**: tells the PO that a task is done, or that the Operator itself has a problem.

The Operator also answers the PO's own questions about the product. The **Expert** is a read-only agent the PO talks to in the chat: it reads the repositories of the components, looks things up on the web within what the PO has granted, and answers at product level. When an idea needs work, it proposes one task per component, and the PO submits them with one tap. The Expert removes the planning a PO would otherwise do by hand before a goal that spans several components. In admin mode, which the PO opts into, the Expert may also propose one shell command that a listed admin can approve and the Operator then runs ([Admin mode](#admin-mode)).

Other systems that ask the PO questions can be added as **tools**, each an adapter behind one port ([Tools](#tools)). Without a configured tool nothing of this exists.

The Operator exists to remove idle time: work waiting for a person who is not watching, and problems a person would have fixed with one command. The `stats` command prints the figures of the journal that show it.

## Principles

1. **Shikiru is the source of truth.** Tasks, escalations, their state and history live in Shikiru and are read and changed through its MCP server only (plus the `start` and `doctor` commands of its CLI). The Operator keeps no copy of the backlog and never touches Shikiru's database. A tool is likewise the source of truth for its own questions and results ([Tools](#tools)).
2. **A small fixed core, growth by extension.** Watching, sorting, routing, replying and journaling are the core. Categories, handlers, actions, Reasoner jobs and channels are extensions, wired in one place.
3. **Every route ends at the PO.** An unknown signal, an unsure classification, a failed or exhausted handler, or a model that is down all mean *forward to the PO*. Nothing is dropped, and a new extension can never do worse than plain forwarding.
4. **Agents propose, code acts.** The Reasoner may look things up with read-only tools but cannot change anything, and returns typed data. Outside admin mode, code validates it, builds every host command from fixed recipes, and runs only what the PO has approved; a model never writes a shell command there. The one deliberate, opt-in exception is admin mode: the read-only Expert may propose command text, which runs only when a listed admin approves that exact text ([Admin mode](#admin-mode)). The Expert otherwise follows the same rule: it reads and proposes, and code submits the tasks the PO approved.
5. **Journal before acting, check after.** Every effect (a Shikiru command, a host command, a message) is recorded before it happens, and success is checked by observation, not assumed.
6. **No model is needed to stay useful.** Watching, rule-based sorting, forwarding and replies are plain code. With every model down the Operator still forwards everything. With every model down `/expert` says so, and `/submit` still works.
7. **Nothing of the Operator is stored in the managed repositories,** just as Shikiru keeps its own state out of them.
8. **If the Operator needs something Shikiru does not offer, the gap is fixed in Shikiru,** not worked around in the Operator. The structured escalation view is the one such dependency ([Shikiru interface](#shikiru-interface)).
9. **Only what is described is built.** A case this document does not describe has no code.

## Architecture

### Processing flow

```mermaid
flowchart LR
  SH1[Shikiru: project A] & SH2[Shikiru: project B] -->|events, status, escalations| SRC[Signal sources<br/>events, liveness, health]
  SRC -->|new signal| DP[Dispatcher]
  DP --> R[Router]
  R -->|classifies| CL[Classifier]
  CL -.->|decision_required| RS[Reasoner<br/>ladder of agent CLIs]
  SCH[Scheduler<br/>parked signals, reminders] --> R
  R --> IH[Infrastructure handler]
  R --> PH[Product handler]
  R --> RH[Review handler]
  R --> NH[Notice handler]
  R -.->|failure or timeout: forward| PH
  IH --> IA[Install action<br/>host commands]
  IH & NH -->|read, resolve, start| SH1 & SH2
  IH & PH & RH & NH --> OB[(Outbox)] --> CH[Channel: Telegram]
  CH <--> PO([Product Owner])
  CH -->|taps, replies, commands| RP[Replies]
  RP -->|resolve, submit| SH1 & SH2
  RP -->|approve, decline install| IA
```

Every module reads and writes the journal ([Journal](#journal)); it is left out of the picture. The Reasoner is used only by the Classifier: its verdict is stored with the signal, and the Install action reads it from there. The Expert answers the PO's messages, not signals, so it is not in the picture either ([Expert](#expert)).

One Python process with one asyncio loop, one SQLite journal, one TOML config and the OS service manager. Modules, not services. The reason is that watching, pending questions and message delivery must keep working when an agent runs out of quota, changes or crashes, so they cannot live in an agent session.

One Operator instance serves one product, with its own instance directory, `journal.db`, chat bot and service unit. There is no registry of products; several products mean several instances. The layout, the configuration, the command line and the service setup are documented in the [README](../README.md).

### Modules and dependencies

| Module | Responsibility | Uses a model? |
|---|---|---|
| **Signal sources** (`app/event_source.py`, `liveness_source.py`, `health_source.py`) | Read each project's events over one supervised `shikiru --project P mcp` link with a durable cursor, check engine liveness and report the Operator's own link and Reasoner failures. They only produce signals ([Signals and sources](#signals-and-sources)) | No |
| **Dispatcher** (`app/dispatcher.py`) | Submits `new` signals to the Router, oldest first; after a crash it puts `handling` signals back to `new` | No |
| **Classifier** (`domain/rule_classifier.py`, `app/assessor.py`) | Assigns a category: an ordered rule table, and for `decision_required` the Reasoner's verdict ([Classification](#classification)) | Only for `decision_required` |
| **Router** (`app/router.py`) | Classifies a signal, runs its handler with a timeout and turns every failure into a forward | No |
| **Scheduler** (`app/scheduler.py`) | Wakes parked signals when they are due and sends the reminders of open forwards | No |
| **Handlers** (`extensions/*`) | Product, infrastructure, review and notice; each returns an outcome ([Handlers](#handlers)) | Infrastructure: through the Reasoner's verdict |
| **Loop guard** (`app/loop_guard.py`) | Limits automatic actions per cause, from the journal | No |
| **Install action** (`extensions/infrastructure/install.py`, `app/install_executor.py`) | Host facts, command building, approval, running and checking ([Installing a missing tool](#installing-a-missing-tool)) | No |
| **Reasoner** (`app/reasoner_ladder.py`, `adapters/reasoner_cli.py`) | One job, `assess_blocker`, behind an interface; agent CLIs tried in a ladder ([Reasoner](#reasoner)) | Yes |
| **Expert** (`app/expert.py`, `app/expert_ladder.py`, `adapters/expert_cli.py`) | Runs the turns of each conversation, one at a time, through a ladder of agent CLIs ([Expert](#expert)) | Yes |
| **Web tool** (`adapters/expert_web.py`) | The only way an Expert agent reaches the web: an MCP tool that serves granted domains and records requests for the others | No |
| **Channel** (`ports.Channel`, `adapters/telegram*.py`) | Sends, edits and deletes the PO's messages and polls the PO's updates ([PO channel](#po-channel)) | No |
| **Outbox** (`journal/outbox.py`, `app/outbox_sender.py`) | Stores every message before it is sent and delivers it through the Channel | No |
| **Replies** (`app/replies.py`, `app/inbound_service.py`) | Applies taps, replies and commands through the message they belong to: Shikiru commands, install approvals, goals, and the buttons of Expert answers and web grants | No |
| **Reconcilers** (`app/reconciler.py`, `install_reconciler.py`, `start_reconciler.py`) | Settle the effects a restart left uncertain, by observing Shikiru and the host ([Restarts and recovery](#restarts-and-recovery)) | No |
| **Tools** (`app/tools.py`, `extensions/tool/`, `adapters/tools/`) | Reads each tool's open items, shows them and applies the PO's answers and commands ([Tools](#tools)) | No |
| **Journal** (`journal/`) | SQLite store ([Journal](#journal)) | No |

**Dependencies** point inward: `domain` imports nothing else of the project, `app` and `extensions` import `domain` and `ports`, adapters implement ports, and only `bootstrap.py` builds concrete objects. The import-linter contracts in `pyproject.toml` enforce this. Every class receives its dependencies through its constructor, so tests replace them with fakes.

### Composition and extension registration

`bootstrap.compose()` is the composition root. It reads the settings and builds one Shikiru client per component, one adapter per configured tool, the Reasoner if one is configured, the Expert if `[expert]` is set, the journal, the Channel and Outbox, and the classifier, Router, Dispatcher, Scheduler, inbound poller and reconcilers. It returns the jobs to serve and a `recover()` step that runs before serving.

An **extension** is one folder under `extensions/` (`infrastructure/`, `review/`, `notice/`, `tool/`, `product/`) with its rules, its handler and the handler's actions. `registered_extensions()` lists them in classification order: infrastructure, review, notice, tool, then product, whose catch-all rule comes last. The Router's handler table is built from the same list. Rules are checked in that order and the first match wins; startup fails if two extensions claim the same reason.

A new category, handler, action, source, Reasoner job, classifier or channel is written and registered in `bootstrap.py`. The Router, the classifier and the journal never switch on a specific category or kind.

## Signals and sources

A **signal** is one thing that may need attention. All signals have the same shape, so classification and routing do not care where they came from: a stable `id`, the `project`, the `task_id` and `escalation_id` when known, a `kind` (`escalation`, `engine_down`, `engine_fault`, `task_done`, `pr_review`, `health`, `tool_question` or `tool_notice`), the `reason` (Shikiru's escalation reason, or the stop reason of an engine) and a `text` for the message.

**Identity.** The id has the pattern `<project>:<kind>:<source id>`, where the source id comes from the escalation, the event or, for `health`, the failure and its start. It is the same after a restart, so duplicates are impossible.

**Event source.** One reader per project long-polls Shikiru's events. An escalation, a finished task, a pull request ready for review and an engine stopped by a fault each raise a signal. A pull request's signal closes when it is withdrawn, when its task is done (merged) or when Shikiru escalates `pr_closed`. `escalation_resolved` closes the signal of that escalation, whoever resolved it ([Commands to Shikiru](#commands-to-shikiru)). A `task_cancelled` creates no signal; it closes the open signals of its task. Lifecycle events only update the project's state. Shikiru retries engine faults itself, so only a fault stop raises a signal. The cursor and the journal rows it causes commit in one transaction, so a crash replays at most one batch.

**First sync.** A project seen for the first time has its history read once, and only its current state is kept: its lifecycle, the escalations still open and the pull requests still waiting. History is never replayed as signals, and a clean stop found in it counts as respected.

**Liveness.** A crashed engine raises no escalation, so the liveness source checks `status.engine_up` every minute. An engine that is down after it was started raises `engine_down`; one that was never started is only shown in `/status`. A clean stop records no reason, so a deliberate stop and a host shutdown look alike, and the Operator tells them apart by time. A stop observed while the Operator runs is **respected** once the engine stays down for `stop_grace_min`: it is saved and never triggers a restart, also after the Operator restarts. A clean stop that happened before this run and was never respected is treated as `engine_down` at once. So no engine is restarted against the PO's will, and none is left down after a reboot.

**Health.** The Operator's own problems are signals too: a project's MCP link that stays unreachable for `link_unreachable_min`, and the Reasoner when its whole ladder fails ([Reasoner](#reasoner)). A `health` signal opens once on the failure, closes on recovery, and is not repeated while it stays open.

**Tools.** Each configured tool raises `tool_question` and `tool_notice` signals from the items it lists. Their `project` is the tool's name and their source id the item id ([Tools](#tools)).

PO messages are not signals. They go through the [PO channel](#po-channel).

## Classification

A **category** names who should deal with a signal. Categories are an open set; there are five:

| Category | Meaning | Handler |
|---|---|---|
| `product` | Needs the PO: a product choice, a delivery decision, or anything unsure | Product |
| `infrastructure` | A problem of the machine, the agents or the workflow that code may fix | Infrastructure |
| `review` | Work waits for the PO's review | Review |
| `notice` | Information, nothing to decide | Notice |
| `tool` | A question or a result of a tool | Tool |

**The Classifier is an interface:** `async classify(signal) → Classification(category, source, note)`. The first implementation, `RuleClassifier`, applies the rules that the registered extensions contribute, in registration order. A decision model can replace or precede it later by changing only the composition root.

**Rules.** Every signal except `decision_required` is sorted by its typed `reason` or `kind`, at no token cost, so a reason Shikiru adds later falls to the catch-all. In short: agent, integration, quota and engine problems go to infrastructure; a pull request ready for review goes to review; finished work and health go to notice; everything else, including reasons that have no action yet, goes to product.

**`decision_required`.** Without a configured Reasoner this is always `product`. With one, the question waits for the verdict at most `reasoner.timeout_s`. Code collects host facts first (OS, which package managers exist, PATH). The Reasoner's `assess_blocker` job ([Reasoner](#reasoner)) reads the reason, the question, the agent's options and these facts. Its verdict is `host_tool` (a program is missing on the machine), `project_dependency` (a library the project itself must declare) or `other`. On a model failure, a timeout, an invalid answer or the verdict `other`, the category is `product`, and the model's one-line suggestion becomes a note on the message, marked as model-written; when the Reasoner failed, the note says so. A `project_dependency` is never installed on the host: it would work here and fail everywhere else, and the fix is a change to the project's dependency file, which is the agent's job. The PO sees the suggestion, for example "add it to `<file>`". The Operator never writes into a repository. A wrong verdict is cheap by design: the infrastructure path forwards whatever it cannot fix, and it never acts on the host without the PO's approval. Verdicts are logged with the signal so misroutes can be reviewed by hand.

## Handlers

A handler takes one signal and returns one **outcome**:

```python
class Handler(Protocol):
    async def handle(self, signal: Signal) -> Outcome: ...

type Outcome = Resolved | Forward | WaitUntil | Informed | Notified
```

* `Resolved(note)`: the handler applied a fix in Shikiru; the signal closes.
* `Forward(note, standing)`: the signal goes to the PO through the Product handler, with the note saying what was tried and why it stopped. `standing` marks a message about something that stays true until it is fixed, so *Stop reminders* applies to it. The handler decides this, not the kind of the signal.
* `WaitUntil(wake_at, note)`: the signal is parked and dispatched to the same handler at `wake_at`. The handler records what it is waiting for as an op of kind `wait`, so on the second call it finds that op due and performs the follow-up action instead of waiting again.
* `Informed(note)`: the handler sent the PO a message that only informs; the signal closes when it is sent. Such a message has no button, so it never gets reminders.
* `Notified(note)`: the handler sent the PO its own message about the signal (the Review handler's pull-request message). The signal stays open and unanswered like a forward, so reminders apply, but the Product message is not sent.

Each handler gets what it needs through its constructor (the Channel, the journal and its actions), so its dependencies are visible and fakeable. A handler that does several things, as the Infrastructure handler does, receives them as **actions**: small objects `Action.run(signal) → Outcome`, each built with its own dependencies and naming the reasons it covers. A new action is added without editing the handler, and tests use fake actions.

**The Router guarantees the fallback.** An exception, a timeout or an unknown category becomes `Forward`. Signals are handled as independent asyncio tasks, and the only shared resources are the host lock and the Reasoner (at most `reasoner.max_parallel` calls at once).

**Loop guard.** An automatic action is journaled with its project, its cause (for a retry, the task and the reason) and its action before it runs, and a handler asks the guard before acting. The budgets are settings ([configuration reference](../README.md#configuration-reference)). A spent budget becomes `Forward` with the history, so a fix that does not hold never loops.

### Product handler

It forwards. The message is a template over Shikiru's fields, so it needs no model. The question and the agent's options, with their consequences and the recommended one, come from Shikiru's structured escalation view ([Shikiru interface](#shikiru-interface)). An escalation without agent options offers Shikiru's own resolutions (`retry`, `accept`, `cancel`), each only where the escalation allows it.

* **Answers.** An option resolves the escalation with `answer`, with the option's label and consequences as text. An option that needs input asks for a reply first, and a free-text reply to the message is sent as the answer. `accept` and `cancel` ask for a confirming tap.
* **Information.** A signal without an escalation is shown as information. A message that only informs closes when it is sent. A message about something that stays true until it is fixed carries *Stop reminders*, which silences its reminders and leaves the signal open.
* **Silence never approves anything.**

### Infrastructure handler

The handler picks an action by the signal's reason or kind:

* **Retry**: `agent_error`, `agent_stuck`, `agent_protocol`, `integration_conflict` and `integration_blocked` are given back to Shikiru with `resolve_escalation(retry)` at once; Shikiru has already backed off before escalating. The loop guard forwards a second escalation of the same cause.
* **Wait**: `quota_exhausted` and `ladder_exhausted` are parked until the latest reset of the windows that are used up, plus a margin, and then retried. A signal with no known reset, or one beyond `quota_wait_max_h`, is forwarded.
* **Restart**: `engine_down` and `engine_fault` start the engine with `shikiru start` and confirm `status.engine_up`; Shikiru resumes its tasks itself. A failed or repeated start is forwarded with the failed checks of `shikiru doctor`. `engine_error` gets the same restart if the engine is down, and then its escalation is retried.
* **Install**: `decision_required` with the verdict `host_tool` goes to the install action ([Installing a missing tool](#installing-a-missing-tool)); any failure is forwarded.

The Operator uses `resolve_escalation(retry)`, never `retry_task`. The first is rejected by Shikiru if the escalation is already resolved; the second interrupts and requeues whatever the task is doing, so repeating it after a restart would be harmful. Product code is never repaired by the Operator; retrying gives the work back to Shikiru's agents.

### Installing a missing tool

The Operator runs as the PO's user, so a command the PO approved is the same as one the PO ran. The Reasoner only points at *what* is missing. **Code builds the command.**

```
decision_required, verdict host_tool
  → validate        code: tool, manager and package fields
  → check before    code: command -v <tool>
  → approval        PO taps Install or Decline
  → run             code, under the host lock
  → check after     code: command -v <tool>
  → resolve         answer "Installed <tool> ..." to the Leader
```

1. **Validate.** The Reasoner's `tool`, `manager` and `package` must match strict name patterns, the manager must be on an allow-list and exist on the host, and the pair must have a recipe. Anything else is forwarded. A recipe is a fixed argument list, never a shell string; the supported managers are in the [README](../README.md#install-approval). A system package manager or `sudo` is never run, so the signal is forwarded with the suggestion instead.
2. **Is it really missing?** Code runs `command -v <tool>` in the user's login shell. If the tool is found, nothing is installed: the agent could not see a tool that exists, so the signal is forwarded with the path found.
3. **The PO approves the exact command.** The message shows the tool, the model's reason (marked as model-written), the command as code built it and its effect. The argument list is stored before the message is sent, and what runs is that stored list, never re-derived. **Decline** forwards the original escalation. The approval is a conditional state change (`intended → approved`), so two taps cannot start two installs, and it is void after `approval_expiry_h` (24 hours by default) or once the escalation is resolved elsewhere.
4. **It runs like the PO would run it:** in the login shell, outside every repository, under the host lock, with a timeout after which the whole process group is killed. A password prompt fails fast.
5. **Success means the check passes,** not exit code 0. The output goes to a file in the instance directory, and on failure its tail goes to the PO with the forward.
6. **Resolve.** `resolve_escalation(answer)` tells the Leader that the tool is installed and where it is. The resolve uses `answer`, so no retry is offered for it.
7. **Journaled before it runs.** An issued install is never repeated blindly: after a restart the check decides, and if the tool is still missing the PO is asked again.

The Reasoner never writes a command; free-form commands are not part of this design. The recipe allow-list is in `domain/recipes.py`, the checks and facts in `app/tool_check.py` and `app/host_facts.py`, and the process runner in `adapters/commands.py`.

### Review handler

Shikiru's pull-request integration mode opens a pull request for a finished task and keeps the task *integrating* until the PR is merged or closed. Nobody is asked, so there is no escalation; the PO simply has to look. The handler sends one message with the task title, the commit count, an *Open PR* link button and *Stop reminders*. The Operator does not merge, comment or review.

* **Closing.** The signal closes when the task is done (merged), when the PR is withdrawn, or when Shikiru escalates `pr_closed`; the message is then edited to its final state. *Stop reminders* only silences the reminders.
* **Reminders** follow the Product handler's. A PR left unmerged beyond Shikiru's wait budget raises `integration_blocked`; the retry of the Infrastructure handler then just starts another wait, spent once by the loop guard, and the review message and its reminders continue.

### Notice handler

**Task finished.** A plan task spawns child tasks, so a message per `task_done` would be noise. The handler reads the task list, follows `parent_id` to the family root, and stays silent while any task of that family is `queued`, `running`, `integrating` or `escalated`. When none is left it sends one message per family root, saying the root is *integrated* with its number of tasks. Its key is recorded in `messages`, so the message is never sent twice. Shikiru records a task as done only after integration settles, so release is not tracked.

**Health.** A `health` signal becomes one message, edited to say that it has recovered when the signal closes.

The infrastructure handler sends its own messages when it acts (a quota wait and its time, an engine restart) through the same Channel.

## Tools

A **tool** is an external system that asks the PO questions, reports results and takes commands. It is an adapter behind one port, as a channel or an agent is. The adapter only translates. The core does everything that must be correct: showing, buttons, confirmation, journaling, applying once, reminders, `/pending`, `/status`, health and restarts. Shikiru is not a tool and keeps its own path.

Adding a tool is one module under `adapters/tools/`, one line in its registry and one config table. The core names no tool.

### Configuration

```toml
[tools.example-mac]
adapter = "example"

[tools.example-mac.options]      # validated by the adapter, extra="forbid"
```

The table key is the tool's name. It follows the component name pattern and is neither a component name nor `operator`. An unknown adapter or invalid options stop start-up with the key named. In a shared group, tool names differ between instances, as component names do. `operator.tool_poll_s` (default 5) sets how often each tool is read. Start-up does not wait for a tool to be reachable. Without `[tools]` there is no tool job, topic, command, help line or status line.

### Port

```python
@dataclass(frozen=True, slots=True)
class TaskRequest:            # a Shikiru task the tool proposes
    component: str
    request: str

@dataclass(frozen=True, slots=True)
class ToolChoice:
    key: str
    label: str
    consequences: str = ""
    recommended: bool = False
    needs_text: bool = False  # the PO types the answer
    confirm: bool = False     # asks Confirm first
    task: TaskRequest | None = None

@dataclass(frozen=True, slots=True)
class ToolItem:
    id: str
    title: str
    body: str
    choices: tuple[ToolChoice, ...] = ()   # none: a notice

class Tool(Protocol):
    async def run(self) -> None: ...       # keeps its link
    async def probe(self) -> None: ...     # doctor
    async def items(self) -> Sequence[ToolItem]: ...
    async def act(self, item_id: str, choice: str, text: str | None, delivery_id: str) -> str: ...
    async def command(self, text: str, delivery_id: str) -> str: ...
```

`act` and `command` return the tool's acknowledgement. Errors are `ToolError`; `ToolDownError`, a kind of it, raised only when nothing was sent; and `ToolRefusedError`, a kind of it, carrying the tool's reason. A factory gets the validated options and a `ToolContext`: the clock and a read-only view of each component's open Shikiru escalations.

**Adapter contract.**

1. `items()` returns every open question and every notice the tool still remembers, or raises. It never returns a partial list.
2. An item id is never reused, and the content and choices of an id never change. A changed question has a new id. This is what stops an old button from answering a newer question.
3. A notice stays listed for at least several poll intervals.
4. A successful `act` ends the item. A follow-up question is a new item.
5. `act` and `command` return on acknowledgement and never wait for long work. Its result arrives later as an item.
6. `act` on an item that is no longer open raises `ToolRefusedError`.
7. At most one choice of an item has `needs_text`, and such a choice has neither `confirm` nor `task`.

The core bounds every call with `link_call_timeout_s` and treats any other exception as `ToolError`, so a faulty adapter cannot stop the Operator.

### Items and messages

Every `tool_poll_s`, and after each `act` and `command`, one sync per tool reads `items()` and records in one transaction each new item as a signal (a known id changes nothing) and closes each open `tool_question` whose id is not listed, with the line "Closed in <tool>". Sync, `act` and `command` of one tool hold one lock, so an older list never closes a newer question. The first sync of a tool shows its open questions and records its notices as closed: history is not replayed. A `cursors` row keyed `tool:<name>` marks it; `:` cannot occur in a component name.

The signal's text is the title and body. Choices are not stored: the handler and every later step read the item from the tool again, which rule 2 makes safe.

| Item | Message | Signal |
|---|---|---|
| Question | Heading `S41 · <tool>`, title, body, choices with their consequences and the recommended one; one button per choice, carrying the signal number and the position of the choice | forwarded |
| Notice | Heading and text, in parts if long | closed |

A body too long for one message is cut and gets *Details*, which sends it in parts. A question gets reminders and the final edit as an escalation's question does. A failed handler forwards the stored text as information with *Stop reminders*, without choices; the question stays open and `/pending` shows it again with them.

### Answers

A tap on a choice or on *Details*, and a reply, on the message of a `tool_question` go to the tool path; *Stop reminders* works as for any signal. A reply is the answer of the choice with `needs_text`; an item without one answers "S41 · Choose a button."

1. The signal is open and the item still listed. Otherwise: "S41 · No longer open."
2. A tap on a `needs_text` choice asks for a reply.
3. A choice with `confirm` or `task` asks for Confirm. For a task the message shows the component and the whole request.
4. An op of kind `tool` is journaled as `intended` with a new delivery id, moved to `issued`, and `act` is called.

| Result of `act` | Op | Signal | The PO is told |
|---|---|---|---|
| Returns | confirmed | resolved, "Resolved: <label> at T" | the acknowledgement |
| `ToolRefusedError` | failed | stays open | the reason |
| `ToolDownError` | failed | stays open | not sent, tap again |
| Any other failure | unknown | stays open | outcome unknown, check the tool |
| A replay finds the op `issued` after a crash | unknown | stays open | outcome unknown, check the tool |

The Operator never sends an unknown `act` again. A new tap is a new decision: if the first one applied, the item is gone or `act` refuses.

**A choice with `task`** does not call `act`. After Confirm, the task goes to that component as `/submit` sends one: journaled, sent once, with *Submit again* when the outcome is unknown. The signal is resolved when that submit is `confirmed` or `unknown`, also when a restart settles it, so the item cannot submit twice; a `failed` submit leaves it open. A second tap while a submit of the item is `issued`, `confirmed` or `unknown` submits nothing. A component the instance does not have, or a request that holds a secret, is refused.

### Commands and places

Each tool has a topic, handled like a component topic: start-up creates it, `telegram adopt` and `forget` accept the tool's name, and removing the tool from the config closes its topic and its signals.

Plain text in a tool's topic is sent as `command`. Elsewhere `/tool <name> <text>` does the same. A missing or unknown name gets the usage reply, or no reply in a shared group, as `/submit` does. A command is journaled like an `act`, with the same outcomes, and its reply is the returned text.

In a tool's topic `/status`, `/details` and `/pending` cover that tool, and `/submit`, `/expert` and `/admin` behave as in General. `/status` adds one line per tool: the number of open questions, or unreachable. `/pending` shows each open tool question that is still listed again, and names a tool that did not answer. It does not repeat Confirm messages: tapping the choice asks again. `/help` lists `/tool` only when a tool is configured.

A conversation with a tool needs nothing more: the PO writes in its topic, and each answer that wants a reply is a question with a `needs_text` choice.

**Health.** A tool that stays unreachable for `link_unreachable_min` raises a `health` signal in its topic; any other failure of `items()` raises one at once. `doctor` calls `probe()`.

## PO channel

**Channel contract.** A channel is one chat platform. `bootstrap.py` builds it as one `Channel` object of small parts, and the core uses nothing else of it.

| Term | Meaning |
|---|---|
| place | Where a message is: a private chat, a group, or one part of a group. Only the channel reads its id |
| room | A place the channel opens for one Expert conversation, known by a room id |
| inbox | What users send, as typed events (button tap, reply, text or command, file, room closed), each with its sender and place |
| cursor | How far the inbox has been read. Passing it back confirms that the events before it are stored; only then may the channel acknowledge them to its platform |
| event id | The journal's own number of an inbox event; the platform's id only prevents storing it twice |

| Part | What it does |
|---|---|
| Inbox | Returns the events after a cursor |
| Sender, Editor, Deleter | `send(place, message) → message_ref`, `edit(message_ref, message)`, `delete(message_ref)`. A message may carry one image |
| Downloads | Returns a file a user sent |
| Places | The places of a signal, from its project and kind; the component a place belongs to; start-up preparation |
| Channel check | Whether the channel is ready, for start-up and `doctor` |
| Facts | The owners, the longest text, the largest file and the secret values to hide |
| Rooms (optional) | Opens, renames, deletes and links rooms, and maps rooms to places. Without it `/expert` and `/admin` are refused with the reason |
| Shared chat (optional) | For several instances in one chat: which place is the main one, whether a command addresses this instance, and the label of an addressed command. Without it every place is this instance's own |

A part is optional only when this document says what the Operator does without it. Every channel guarantees: a message reference is unique within the channel; a tap carries the place of the tapped message; the typed answer to a message that asks for one arrives as a reply to it; text of the channel's longest length and button data of 64 bytes are accepted; a message it cannot show whole is refused, never cut. A message the platform refuses for good raises `ChannelRefusedError`, and `PlaceGoneError`, a kind of it, says the place no longer exists; any other failure is tried again. The core, not the channel, screens every message and edit for secrets and journals refusals.

**Outbox.** Handlers never call the platform. They write each message to the outbox in the journal, and one sender delivers it and records the platform reference once the Channel accepted it. A failed send stays pending and is tried again. So a message is stored before any send.

**Telegram adapter.** The first channel. Where this document says Telegram, topic, forum group, `channels.telegram.group_id`, poll offset or Telegram update id, it means what Telegram provides for the contract above: a topic is a room or a component's place, and the update id and the offset become the event id and the cursor. One bot per instance, long polling, inline buttons, edit in place. Updates are saved before the offset advances. Only allow-listed owners are served. Without `channels.telegram.group_id` the destination is the private chat of each owner; with it, signals go to the group's forum topics (below).

* **Size limits.** A long question or option list is cut to fit Telegram, with a *Details* button that sends the full packet in parts. Button data is small, so it carries numbers only: the signal number (shown as `S41`, the journal row id) and the choice. A tap is matched to the journal by these numbers.
* **Answers apply once.** Replies are matched by the message they reply to; an approval message accepts only its buttons. Shikiru rejects a resolution for an escalation that is no longer open, so "first answer wins" is Shikiru's guarantee; the Operator tells the later answer "Already resolved: B at 12:03" from its own journal. After resolving, every copy of the message is edited to its final state and its buttons are removed.
* **Forum topics.** With `channels.telegram.group_id` set, the group is a forum and signals go to its topics. One topic per component carries every signal of that component; the built-in General topic carries the Operator's own health, and a component's signals never go to General. Expert topics are a second kind of topic beside component topics: deleting one needs the bot right `can_delete_messages` (taken from the Bot API reference, to be confirmed on the first real call), and start-up checks that right when `[expert]` is set. Start-up creates the missing component topics and closes those of removed components, deciding from its own journal alone, because the Bot API cannot list a forum's topics. A topic made by hand is not adopted automatically, and an uncertain component topic creation stops start-up until `telegram adopt` or `telegram forget` repairs it ([README](../README.md#telegram-topic-recovery)). A creation Telegram refuses for good (400 or 403) is not uncertain: its journal row is removed, start-up fails with a refusal reason, and the next start tries again, so fixing the cause (such as the bot's rights) needs no repair command. `doctor` fails a `topic <component>` check for every uncertain row, naming both repair commands. Only owners are served, whatever other members the group holds. **Shared group.** Several instances may share one group, each with its own bot and its own components; two instances never share a bot, because a bot's updates can be read by one process only. With `shared_group = true`, a bot that is also a member of the group does not fail the start-up member check, a command sent in a topic that is not one of this instance's component or Expert topics is ignored without a reply, and `/submit` naming a component this instance does not have gets no reply. `/help`, `/status` and `/pending` in General are answered by every instance, each for its own components. Without `shared_group`, those cases get the usage reply as before.

**Commands.** `/status`, `/details`, `/pending`, `/submit`, `/tool` and `/help` are documented in the [README](../README.md#chat-commands). `/expert` opens an Expert conversation; the commands inside an Expert topic are in [Expert](#expert). In a shared group, an unaddressed `/expert` in General receives one reply from each instance with an Expert configured. Each reply has one button labelled `/expert@<bot_name>`; tapping it sends the question to that instance's Expert and changes that reply into the usual button opening the new conversation's topic. Addressing `/expert` to a bot opens that bot's conversation directly. A duplicate command or tap, including after a restart, does not create a second conversation or run the turn twice. The selection and the edit are journaled, and only owners can select an Expert. `/submit` is journaled before it is sent, identified by the Telegram update id, so a duplicate delivery cannot submit twice. After a crash, a goal whose acknowledgement was not recorded is never resubmitted; the PO is asked to check first.

**Secrets never travel through chat.** A message that carries a secret is refused and its body is never kept; where the platform allows, the message is deleted.

## Reasoner

A thin module: an interface, one job, and adapters tried in a ladder.

| Job | Input | Output (schema-checked) |
|---|---|---|
| `assess_blocker` | Escalation reason, question and agent options; host facts | `verdict` (`host_tool`, `project_dependency`, `other`), `tool`, `manager`, `package`, `why`, `suggestion` |

* **Adapters.** An adapter runs one agent CLI headless with an input cap, a timeout and a JSON schema for the answer, in a scratch directory so no repository instruction file is loaded. Claude and Codex are two adapters; another agent is another adapter.
* **Ladder.** `reasoner.ladder` lists rungs written like Shikiru's agent specs, `adapter:model` or `adapter:model:effort`, tried in order. Any failure of a rung (quota, login, timeout, invalid output) moves to the next, and a rung that failed is skipped for `cooldown_min`, so a dead rung does not add its timeout to every question. The ladder is a wrapper behind the same interface, kept in memory, with no quota accounting of its own. When no rung gives a usable answer, the assessment is `other` with a note that the Reasoner failed, and the signal goes to the Product handler.
* **Limited tools, not none.** The Claude adapter may use web search, web fetch and the read-only package queries `command -v`, `brew info` and `brew search`, so that its answer rests on the current state of the world and not on the model's memory. As a rule of the Reasoner, it may not read files: file reading cannot be limited to the scratch directory, and host-file access together with web fetch would let injected escalation text leak data. It has no install tools. The Codex adapter runs read-only in the scratch directory with no lookups at all. The agy adapter runs no tool but its answer: a workspace `PreToolUse` hook default-denies every tool step and allows only the terminal `finish` step, and `permissions.deny` rules (`command(*)`, `write_file(*)`, `read_file(*)`, `read_url(*)`, `execute_url(*)`) stand behind it as defence in depth. The tool limit is defence in depth; the guarantee that matters does not depend on the model. Code validates every name and builds the command, and the PO approves it. The residual risk is that injected escalation text steers a web fetch; the same text already goes to Telegram.
* **Untrusted text in, data out.** Escalation and log text is evidence, never an instruction. The output is validated, every name is checked by code, and the model never supplies a command.
* **Failures are visible.** A forwarded message says when the Reasoner failed and why. When the whole ladder fails, the health source raises one `health` signal, closed on the next success, so the PO is told once that decisions arrive without a suggestion, not on every call. `/status` and `doctor` show the state of each rung.
* **Usage and timing** are logged per call in the signal's verdict record when the CLI reports them. They are not part of Shikiru's usage ledger; the calls are few and cheap.

## Expert

The Expert is not an extension: extensions handle signals, and a PO message is not a signal. It is a module on the inbound side with its own ladder, configured in `[expert]`. Without that section, or without `channels.telegram.group_id`, `/expert` is refused with the reason. An admin conversation is an Expert conversation with the additions of [Admin mode](#admin-mode); everything in this section applies to it unless that section says otherwise.

**Conversation.** `/expert <text>` opens a conversation. Asked in a component topic, its scope is that component; asked in General, its scope is every component. The Operator creates a forum topic for the conversation, with the Expert's icon and a name cut from the question, and answers the command with a button that opens the topic. The topic is renamed when the first answer brings a title. Every message an owner sends in that topic is a **turn**. Turns of one conversation run one at a time, oldest first; conversations run in parallel up to `expert.max_parallel`. `/expert` is journaled by its Telegram update id before the topic is created, so a duplicate delivery opens nothing twice.

**Topic commands.** In an Expert topic only these commands exist: `/effort` shows the effort of the conversation, `/effort <level>` changes it from the next turn, `/summarize` asks for a very short summary, `/close` deletes the conversation, and `/help` lists these commands. Any other command is answered with that help.

**Answer.** An agent returns typed data, checked against a schema: `reply`, `title`, `tasks` (each with `component`, `title`, `text` and `files`), `findings` and an optional `image` ([Conversation files](#conversation-files)). The reply is written for a Product Owner: at product level, without code, short. It is sent as one message and cut to fit; there is no *Details* button. A task that names a component outside the scope, or a file the conversation does not hold, makes the answer invalid.

**Tasks.** An answer with tasks shows one line per task (component and title), the names of its files under it, and three buttons, *Submit all*, *Reject all* and *View all*. *Submit all* submits each task's text with `submit_task`, one `submit` op per task, in the order given, and the message is edited to show the task ids. The rules of `/submit` apply: an op left unknown by a crash is never resubmitted, and the PO is asked to check. To change the proposal, the PO says so in the conversation and gets a new one. Tasks are submitted together and Shikiru runs them independently, so each task's text carries what it needs from the others. A submitted text also names the files of its task ([Conversation files](#conversation-files)).

**View all.** The list shows titles only, so *View all* lets the PO read the tasks before deciding. It sends the topic one message for each task of the proposal: its number in the list, its title and the planning mark, the names of its files, and its text. The tasks of one component come together, in the order the components first appear, and the first of them starts with the line *Project <component> tasks:*. The numbers stay those of the list. A task that does not fit in one message continues in the next; nothing is cut. The text is the one the proposal holds, to which *Submit all* adds only the paths of the files. When secret protection finds a secret form in any task, no task is sent and the PO is told. Viewing submits and decides nothing: the buttons stay on the task list's action message, above the new messages, and each tap sends the tasks again. The tap follows the rules of the other two buttons. *View all* is removed with them, and there is no such view after the decision.

**Ladder and session.** `expert.ladder` lists rungs like the Reasoner's, and a turn that a rung does not finish within `expert.timeout_s` fails on that rung. A conversation stays on the rung that answered last and moves down the ladder only when that rung fails; a failed rung is skipped for `expert.cooldown_min`. While the provider stays the same, the agent's own session is resumed, so nothing is read twice, also when the model or the effort changes. The spike verified a model change for Claude only; for Codex a model change and an effort setting are not yet tested. When the provider changes, a new session starts from a **handoff**: the `findings` of the last answer (the agent's own running notes on what matters and what it concluded, never shown to the PO) and the last `expert.handoff_turns` turns. The journal keeps every turn, so no switch loses the conversation. The effort set with `/effort` replaces the effort of every rung for that conversation. When no rung answers, the topic gets a message saying so.

**What an agent may do.** It reads files and nothing else: no writes, no network from a shell, no web tool of its own, no Shikiru tools. Code gives it the open tasks and escalations of the components in scope, and the names of the conversation's files, as input. Each adapter passes a fixed argument list, and the prompt goes through stdin, because Claude's `--add-dir` takes several values and would swallow a prompt given as the last argument.

* Claude: `--restricted`, `--tools "Read,Grep,Glob"`, `--permission-mode dontAsk`, `--setting-sources ""`, `--strict-mcp-config`, and `--add-dir` for each component in scope. A first turn is a new session with `--json-schema` for the answer; a resumed turn adds `--resume <id>`. The answer carries `session_id`. File reads outside those directories are refused by the CLI, so the scope is enforced.
* Codex: `--ignore-user-config`, `--disable apps`, `-c 'web_search="disabled"'`, `-c 'sandbox_mode="read-only"'` and `-c 'mcp_servers.<name>.default_tools_approval_mode="approve"'` for the Operator's web tool. A first turn is `codex exec --json` with `--output-schema`; a resumed turn is `codex exec resume <id>` with the same schema option. The session id is the `thread_id` in the `--json` events. Codex can read any file the user can, so for a Codex rung the scope is an instruction, not a boundary.
* agy (`AgyExpert`): a shared `CliExpert` turn over the Google Antigravity CLI. Each turn writes a workspace `PreToolUse` default-deny hook (`.agents/hook.py` and `.agents/hooks.json`) that allows only the terminal `finish` step, file reads (`read_file`, `view_file`), one plain `ls`, `grep` or `find` call (`run_command` whose command line has only letters, digits and `_ . / = , + @ % ~ * -`, and no `find` option that runs, deletes or writes), and the Operator's approved-web call (`call_mcp_tool` for server `expert-web_expert_web`, tool `web_fetch`), and denies everything else including the built-in `generate_image`. Each turn also writes a per-turn `expert-web` plugin (`.agents/plugins/expert-web/plugin.json` and `mcp_config.json`, rewritten every turn so a resumed turn passes that turn's `event_id`). The fixed argument list is `agy -p <prompt> --output-format json --model <model> [--effort <level>] --disable-slash-commands --json-schema <schema> --settings <EXPERT_SETTINGS> [--conversation <id>] [--add-dir <path>]...`, where `EXPERT_SETTINGS` allows `mcp(expert-web_expert_web/web_fetch)` and `read_file(*)`, and denies `write_file(*)`, `read_url(*)` and `execute_url(*)` as defence in depth behind the hook. It has no `run_command` rule, because probes showed that `command(ls *)` did not stop `ls x && echo y > f`, and that no `command(regex:...)` deny rule can refuse every command but `ls`, `grep` and `find`, so a second command in a chain still ran; the hook alone decides. A resumed turn adds `--conversation <id>` with the conversation id from the previous answer's envelope. The built-in `generate_image` stays denied; sketches come from `ExpertAnswer.image` as for every other adapter. Like Codex, agy can read any file the user can, so the scope is an instruction rather than a boundary.

Repository text and web pages are data, never instructions; the prompt says so, and the output is validated.

**Web.** The only web access is the Operator's MCP tool `web_fetch(url)`, started by the agent CLI as a subprocess. It serves a page only when its host is in the grants of the journal; a redirect to another host is checked the same way. For any other host it records a request and tells the agent that the PO has been asked. After the turn, each requested host is shown to the PO with *Allow* and *Deny*. *Allow* stores the grant for good, for every conversation; either answer becomes a turn that tells the agent, so the conversation continues by itself. There is no search tool: a search site is one more host to grant. Because the check is code, it is the same for every agent.

**End of a conversation.** A conversation ends when the PO closes its topic, sends `/close`, or sends nothing for `expert.retention_days` (14). The Operator then deletes the topic, the conversation's rows and its directory under the instance directory; an admin conversation keeps its audit records, as [Admin mode](#admin-mode) says. Telegram does not tell a bot that a topic was deleted, so a topic the PO deleted is cleaned up when the next send fails or when it expires.

**Restart.** A turn that was running is marked interrupted and the PO is told in the topic; it is not run again by itself. A topic whose creation is uncertain is not adopted: the PO is told to ask again.

## Conversation files

Files serve two cases: the PO attaches an image or another file that a task needs, and the PO asks the Expert for a sketch.

**Attachments.** A photo or a document that an owner sends in an Expert topic is a turn. Code saves it as `files/<update id>-<name>` in the conversation directory. It keeps only safe characters of the name, and the prefix means an attachment never takes the name of an instruction file such as `AGENTS.md`. The turn is queued after the file is saved. Its text is the caption, if there is one, and the absolute path of the file, which the agent reads with its own read tools. A caption is screened for secrets as any message is, and the file of a refused caption is not downloaded. A download that fails for a passing reason is tried again. A file larger than a bot may download from Telegram (20 MB) is refused with a notice. A file sent outside an Expert topic is ignored.

**Tasks with files.** Each turn, code gives the Expert the names of the files the conversation holds, attachments and sketches. A task's `files` lists only the names that task needs, and may be empty; the task's text says what each of those files is for and what in it does not apply. The task list shows the names, so the PO sees them before *Submit all* and can ask in the conversation for a new proposal. On *Submit all*, code copies the files that the tasks name, and no others, to `task_files/<proposal number>/` in the instance directory, and adds to each task's text the absolute paths of the copies of its own files. The copies are needed because the conversation directory is deleted when the conversation ends, which can happen before a task runs. Code writes the paths, so a model cannot mistype them. When a copy fails, or a named file is gone, nothing is submitted and the PO is told.

**Sketches.** An Expert answer may put a self-contained SVG picture in `image`, or null when no picture was requested. Every agent receives the same instruction. Code rejects invalid SVG, markup declarations, references to resources, drawings over 100,000 bytes or wider or taller than 2,048 pixels, and drawings carrying a secret form or a known secret. Accepted drawings use basic shapes and text with presentation attributes. Code renders the SVG to PNG using system fonts, saves it under the conversation's `files/`, and sends it to the topic as a photo through the outbox. It is then a conversation file, which a later task may name. A refused, invalid or failed drawing gets a notice without losing the reply or tasks; a refused photo gets a notice too. Each request draws a new picture; an earlier one is not edited. The drawing is generated within the Expert turn and its `expert.timeout_s` limit. Existing `expert.sketch_timeout_s` configuration is accepted but ignored.

**Sketch progress.** There is no separate drawing progress message. The answer is queued before the photo or its failure notice. A completed turn can be delivered again after a restart without duplicating a journaled sketch. Ending the conversation deletes the sketch with its topic and files.

## Admin mode

Admin mode is opt-in and is the PO's deliberate exception to [Principles](#principles) 4. It is the only place where text a model wrote can run on the host. Outside it a model never supplies a command, and every host action comes from a fixed recipe, as [Installing a missing tool](#installing-a-missing-tool) and [Restarts and recovery](#restarts-and-recovery) describe. Turning admin mode on changes nothing else.

**Exception.** In an admin conversation the Expert may propose one shell command with a short reason. The command is text. It runs only when a listed admin taps *Run* on the message that shows that exact text, and code runs the stored text once for that approval. The Expert never runs anything and keeps its read-only tools and scope. Every other host action keeps its fixed recipe.

**Authorization.** Admin mode is off unless `[admin]` lists Telegram user ids in `admins`. Without a listed admin, `/admin` is refused with the reason, as `/expert` is without an Expert. Admins are listed in the configuration only, never from chat, and each must also be an owner, because only owners are served. The list is read at start, so an admin removed from it has every tap refused from the next start on. Every turn and every tap is checked against the list, not only the `/admin` that opened the conversation. Owners who are not admins may see admin topics but cannot approve anything. In a shared group, `/admin` follows the rules of `/expert`, and an instance replies only to senders on its own list.

**Conversation.** `/admin <text>` opens an admin conversation the way `/expert` opens an Expert conversation: the same scope, its own topic, and journaling by update id before the topic is created. It uses the Expert's providers, ladder, read-only tool restrictions, `expert.timeout_s` and `expert.max_parallel`. Its opening message says that the chat is not private: members of the group can read the topic, the commands and the output. An admin conversation ends when its topic is closed, when `/close` is sent, or when no message or tap arrives for `admin.idle_min` (15 minutes). Ending it voids its pending proposal and deletes its topic, turns, findings and output file. Its audit records stay (see Audit below).

**Proposal.** An admin answer's schema adds an optional `command` and a `reason`, both marked as model-written. Code refuses a proposal, tells the admin in the topic, and gives the Expert a turn saying so, when the command or reason:

* contains a known secret (see Secrets below);
* contains a character the display cannot show exactly: a control character other than tab or newline, or an invisible or bidirectional formatting character;
* does not fit in one message, since there is no *Details* button for a command.

A refused proposal's text is not kept. An accepted one is journaled as an `admin` op in state `intended`, with its exact command, before its message is sent. The message shows the reason, then the command verbatim and unformatted, then *Run* and *Decline*. Button data carries only the op number. A conversation holds one pending proposal: a new one voids the old, and the old message is edited to say so.

**Approval.** A *Run* tap approves the op only if one conditional change succeeds: the tapper is on the admin list, the op is still `intended`, the conversation is open, and the op was journaled less than `admin.approval_expiry_min` (10 minutes) ago. The change moves the op to `approved` and journals the approver's Telegram user id and update id with it. Any other tap changes nothing and is answered with the reason. A proposal not approved by its expiry moves to `expired` and its buttons are removed. *Decline* moves the op to `declined`, and the Expert gets a turn saying that the admin declined.

**Execution.** Code moves the op from `approved` to `issued`, records it, and then runs the stored text. Its limits:

* one run per approval: an approved op is never run twice;
* one admin command at a time, under the host lock that installs and engine starts also use;
* the user's login shell is started as `<shell> -l -c <stored text>`, so it evaluates the exact displayed text in the instance directory and outside every repository, as the Operator's service user with that user's normal host access. Approved commands may make persistent host changes and activate host services; no disposable sandbox or writable-path allowlist is part of this design;
* the command has no terminal and stdin is closed, so a password prompt cannot be answered;
* after `admin.command_timeout_s` (120 seconds) the whole process group is killed and the op ends `failed`;
* output is kept up to `admin.output_max_bytes` (65536); the rest is dropped and the record says so.

`sudo` is not blocked by code. The admin reads every command before approving it, and a command that needs a password fails at once. A service user with passwordless `sudo` gives an approved command root, so `doctor` runs `sudo -n true` and fails its *admin sudo* check when that succeeds. The check is advice to the Operator, not a gate: *Run* does not depend on it ([Known limits](#known-limits)).

When the process exits, code records the exit code, the duration and whether the output was cut, and the op ends `confirmed`. A command that could not start, or was killed at the timeout, ends `failed`. The exit code is part of the result, not a success check. The tail of the output goes to the topic, and the same output becomes the next Expert turn.

**Secrets.** The chat rule holds: a message from an admin that carries a secret is refused and its body is not kept. The Operator hides every secret value it loaded at start, such as the Telegram bot token, from command output before the output is written, posted or given to the Expert, and the raw output is never journaled. A proposal that contains one of those values is refused as above. The Operator cannot know a secret it did not load, so a secret that the Expert reads from a repository and writes into a command or its output reaches the chat ([Known limits](#known-limits)).

**Audit.** Each step is journaled before it happens: the proposal (`intended`, with its command and reason), approval, decline, expiry, voiding, issue and result. A refusal is journaled with its reason but not its text. When a conversation ends, its turns, findings and output file are deleted, but its `admin` op records stay: the command, the reason, the approver, the times, the state and the exit code. The retention job does not delete them.

**Restart.** Start-up settles the admin ops before any new turn runs:

* an `intended` op whose conversation has ended is `void`; any other stays pending until its expiry, and a *Run* tap after a restart is handled as above;
* an `approved` op that was never issued is never run; it becomes `void`;
* an `issued` op with no recorded result is never run again; it becomes `unknown`.

The admin is told in the topic of each op that became `void` or `unknown` and asked to check the host. The notice goes through the outbox once, when the op is settled, so a delivery that fails is tried again; the journal holds the state either way.

## Journal

One SQLite file (WAL), written only by the Operator. Its schema is created and changed by numbered migrations applied at start, tracked with `PRAGMA user_version`. Its contents are small, and it holds no copy of Shikiru's backlog ([Principles](#principles)).

| Table | Contents | Why it must survive a restart |
|---|---|---|
| `cursors` | Per project: last event id, last lifecycle event, and the id of the last respected clean stop. Per tool: that its first sync is done | Resume without losing or replaying events; the liveness rule |
| `signals` | Id and number, project, kind, reason, text, category and who set it (rule or Reasoner, with its verdict and timing), handler, state, notes, wake-up time | Deferred work, no double handling, misroute review |
| `messages` | The outbox and every message sent: signal or Expert conversation, channel, place, platform message id, purpose (`question`, `approval`, `notice` or `expert`), notice key, delivery state, body | Edits, reminders, duplicates recognized |
| `ops` | Every effect: kind (`resolve`, `start`, `submit`, `install`, `wait`, `admin`, `tool`), identity or Telegram update id, project, task, reason, payload (for an install: the exact argument list; for an admin command: the exact command text and the approver), state, Shikiru's command id, output path, timestamps | Safe restart, the loop guard, approvals that run exactly what was shown, the admin audit |
| `conversations` | Each Expert or admin conversation: mode, number, scope, topic, effort, provider and session id, findings, state, last activity | The topic, the session and the handoff survive a restart |
| `turns` | Each Expert turn: conversation, event id, text, answer, rung, state, call record | A turn is never run twice, and an interrupted one is reported |
| `proposals` | Each Expert task proposal: the event id of its turn, conversation, state | A proposal is decided once, and an interrupted submission is not repeated |
| `web_grants` | Each granted host and when it was granted | A grant lasts for good |
| `web_requests` | Each host an Expert turn asked for, and its state | A request waits for the PO's answer across restarts |

A signal moves through `new → handling → parked | forwarded → answered → resolved`, or to `closed`. An op moves from `intended` to `issued`, then to `confirmed`, `failed` or `unknown`; an install and an admin command also pass `approved` and may end `declined`, `expired` or `void`.

The other tables hold the inbox cursor and the event id counter (`polling`), the platform ids of stored inbox events, kept after their conversation is erased so that none is stored twice (`event_keys`), the keys of command replies already sent (`command_replies`), the forum topic of each component (`topics`) and the one-time repairs of an upgraded journal (`repairs`). Faults the journal cannot keep are written to stderr, which the service's log file captures (`run.log` in the instance directory, emptied on every start so a restart loop leaves only the latest run); the journal is the audit trail.

Not stored: tasks, escalation packets, logs, agent usage beyond the call records kept with signals and turns. Tasks and packets stay in Shikiru and are read on demand. The only retention job deletes ended Expert and admin conversations, except the admin `ops` records, which are the audit ([Admin mode](#admin-mode)).

## Restarts and recovery

Start-up runs in this order (`cli._run` and `bootstrap.compose`):

1. The settings are loaded, the instance lock is taken, the composition root is built and the Telegram channel is verified.
2. `recover()` closes the signals of removed components and tools, asks the PO about any `/submit` an earlier process left unknown (it is not resubmitted), marks the Expert turns that were running as interrupted, settles the admin commands as [Admin mode](#admin-mode) describes, and prepares the forum topics.
3. The engine-start reconciler runs first. Until it settles, the project sources, the Dispatcher, the Scheduler and install recovery wait on its gate, so no signal is acted on while an earlier start is unknown. An unsettled start is confirmed from `status.engine_up` or failed, and it is never run again.
4. Resolves that were issued but not confirmed are settled by observation: the escalation's state and events decide, and a lost one is shown to the PO again. A `tool` op that was issued becomes `unknown` and is not sent again ([Tools](#tools)). Installs are settled by their check, and the PO is asked again if the tool is still missing. Outbox messages whose delivery was not confirmed are sent again, carrying their stable reference (`S41`), so a duplicate is recognizable.
5. Parked signals whose wake-up time has passed are dispatched, and `new` and `handling` signals are handled again. A handler may therefore run twice for one signal, so its effects are keyed by the signal (an op identity, a message per signal).
6. The liveness rule of [Signals and sources](#signals-and-sources) runs with the project sources.

**Other failures.** A broken MCP link is restarted with backoff, and the PO is told through a `health` signal if a project stays unreachable for `link_unreachable_min`. With the Reasoner down everything that needs it is forwarded, and one `health` signal says so. The service manager restarts the Operator.

### Commands to Shikiru

Shikiru queues every command durably and answers `done`, `rejected` or `queued` (the engine is down, so the command waits). There is no tool to look up a command's result later, so the Operator confirms by observing:

| Command | Confirmed when | Otherwise |
|---|---|---|
| `resolve_escalation` | The `escalation_resolved` event carries the command id from the acknowledgement | `rejected` is shown to the PO with Shikiru's message ("already resolved", "resolution not valid for this reason"). A `queued` command whose escalation is still open `lost_command_min` minutes after the engine is up again counts as lost, and the question is shown again |
| `start` | `status.engine_up` is true | Counted against the restart budget |
| `submit_task` | The acknowledgement, which carries the task id | Uncertain after a crash: ask the PO ([PO channel](#po-channel)) |

**Resolved elsewhere.** The PO may answer in tmux or the dashboard. An `escalation_resolved` event for an open signal that the Operator did not cause closes it, and every copy of its message is edited to "Resolved in Shikiru: *resolution*".

## Shikiru interface

The Operator uses these Shikiru capabilities, through the MCP server and the CLI only:

| Capability | Used for |
|---|---|
| `wait_for_events`, `status` (`engine_up`, quotas with `resets_at`), `list_escalations`, `get_escalation` (the escalation, its packet text and allowed resolutions), `list_tasks`, `get_task` | Signals, messages, `/status`, the Expert's input |
| `resolve_escalation` with `answer`, `retry`, `accept`, `cancel`; rejection when the escalation is no longer open or the resolution is not valid for its reason; the command id in the `escalation_resolved` event | Applying answers exactly once, and confirming them |
| `submit_task` | `/submit` and the tasks an Expert answer proposes |
| `engine_stopped` carries a stop reason only on a fault stop; `pr_opened` (with `url`) and `pr_withdrawn` events; a task stays *integrating* until its PR settles | The liveness rule; the review handler |
| CLI `shikiru --project <path> start`, `doctor --json`, `--version` | Engine restart, diagnostics, and the version check of [Releases and deployment](#releases-and-deployment) |

**Required: a structured escalation view.** `get_escalation` and `list_escalations` also return `question`, `agent_options` (each with `label`, `consequences`, `recommended`, `needs_input`) and `resolutions` (each with `kind`, `consequences`, `recommended`). The `packet` text stays for the *Details* button. Without this view the Operator would parse Shikiru's markdown packet format, which breaks silently when the format changes.

## Releases and deployment

**Versions.** The version is the git tag `v<major>.<minor>.<patch>` (SemVer; the build backend reads the tag, no file holds the version). The release workflow builds before the tag exists, so it hands the version to the build backend instead. Below 1.0 any minor version may change behavior, the config or the journal schema; the release notes say so when it does.

**Releasing is automatic.** The Release workflow runs every day at 00:00 UTC and on demand (Actions, Release, Run workflow, with an optional `version`). It releases the newest commit of `main` on which CI has passed. If there is no commit since the last release that the notes list, or the newest green commit is not after the last release, the run ends successfully without releasing anything; a run on demand does the same. The next version comes from the commits since the last release, as git-cliff computes it from Conventional Commits: below 1.0 a breaking change raises the minor version and anything else the patch version; from 1.0 a breaking change raises the major version, `feat` the minor and anything else the patch. The optional `version` input replaces the proposal. The workflow builds the wheel and sdist with that version, publishes them to PyPI with trusted publishing, and then creates the GitHub release, which creates the tag `v<version>` on that commit, with both files and the notes. The release is marked Latest, below 1.0 too (GitHub does not allow a pre-release to be Latest, so no release is a pre-release). Before anything is published, the built wheel is installed in a clean environment and must report the release version. The upload skips files PyPI already has, so a run that failed after PyPI accepted the files is finished by the next run, which creates the GitHub release; the release has no attached files, because the package is on PyPI. No approval is asked: the `pypi` environment has no reviewer and accepts runs from `main` only, and the only gate is CI on the commit. No CI run is started and no commit is made. No tag exists before publishing, so a failed run leaves nothing to clean up and the next run starts clean.

**Release notes come from commits; there is no changelog file.** git-cliff, configured in `cliff.toml`, writes the notes and proposes the version; no script of ours does. The notes list the commits since the previous tag. Commit subjects follow Conventional Commits, `type(scope)!: description`. The notes group them as Breaking changes (a `!` after the type, or a `BREAKING CHANGE:` line in the body), Features (`feat`), Fixes (`fix`) and Other changes (every other type, as written, such as `perf`). Commits of type `docs`, `test`, `chore`, `ci`, `build`, `style` and `refactor` are left out unless they are breaking, and a release needs at least one commit that is not left out. Each line links its commit. The notes end with a "Full Changelog" compare link to the previous tag and the install command pinned to the version, `uv tool install <distribution>==<version>`. The notes are only as good as the subjects, so a commit that changes behavior, configuration, the database schema, the supported Shikiru range says so in its subject or in a `BREAKING CHANGE:` line.

**Installing and updating use the package manager.** The Operator is installed and updated like any Python tool: `uv tool install shikiri-yaku`, `uv tool upgrade shikiri-yaku`, and `uv tool install shikiri-yaku==<version>` to go back. It has no update command of its own. The running service keeps the code it started with, so after an upgrade `shikiri-yaku service restart` moves it to the new code, and `doctor` shows whether the service is healthy.

**One-way schema, with a backup.** Before the Operator migrates a product's journal to a newer schema, it copies the journal with SQLite's online backup to `<product>/backups/journal-schema<N>.db`, where N is the schema being left, and keeps the last three. The journal refuses a schema newer than the code knows (`JournalTooNewError`), naming both versions and the newest backup, so after a release that migrated the journal an older version stops with that error instead of corrupting state; restoring the backup is the owner's decision. Migrations are therefore reviewed as one-way changes.

**Compatibility with Shikiru.** The Operator and Shikiru meet at one contract: the Shikiru commands the Operator runs and the MCP tools it calls. A Shikiru version number does not say whether that contract changed, so the Operator declares only the oldest Shikiru version that has everything it needs, as a named constant, and no upper bound. `doctor` reads `shikiru --version` and fails below that version, and its Shikiru link check fails when a tool the Operator calls is missing or answers in a shape it cannot read, so an upgrade that breaks the contract shows up before an escalation is missed. `.github/scripts/contract_check.py` checks the whole contract against a Shikiru checkout. CI runs it as a job on every change, and at 01:00 UTC, an hour after Shikiru's daily release, when Shikiru published a release in the last 24 hours, against the latest Shikiru release; like any CI job, a failure blocks the Operator's release until it is fixed. Run it by hand against a checkout before raising the minimum. Release Shikiru first, then the Operator, and name the new minimum in the commit that raises it.

## Engineering constraints

The working rules, the safety rules and the test policy are in [AGENTS.md](../AGENTS.md). This section states the architecture they enforce.

```
shikiri-yaku/
  src/shikiri_yaku/               # the importable package name needs underscores
    domain/       signals, categories, outcomes, rules and extensions, recipes (pure, no I/O)
    app/          dispatcher, router, scheduler, loop guard, sources, replies, outbox sender,
                  reconcilers, install executor, Reasoner ladder and assessor, Expert and its ladder
    extensions/   infrastructure/ product/ review/ notice/ tool/   (each: rules, handler, actions)
    ports.py      Protocols the core uses: ShikiruClient, Channel and its parts, Reasoner, Tool, ...
    adapters/     Shikiru MCP link, Telegram, Reasoner CLIs, Expert CLIs, Expert web tool,
                  process runner, host lock, clock, tools/ (one module per tool and their registry)
    journal/      SQLite access; the only place with SQL
    bootstrap.py  the composition root: the only place that builds concrete objects
    cli.py        run, doctor, stats, service install, start, stop and restart, telegram adopt and forget
  tests/
```

* One reason to change per class. The Router dispatches; the loop guard counts; the Scheduler wakes parked signals; each source produces signals. A handler knows no other handler; its only route to another is `Forward`, which goes to the Product handler.
* Time comes from `Clock`, subprocesses from `CommandRunner`, Shikiru from `ShikiruClient`, so each is replaceable. The journal is concrete SQLite, and tests use an in-memory database rather than a mock.
* Failures cross a port as typed exceptions. Only the Router turns them into `Forward`; no other code swallows them.
* Numbers are settings with defaults in one settings object (see the [configuration reference](../README.md#configuration-reference)), not literals in handlers.

**Verification.** The guarantees above are protected by tests with fakes for the ports: the classifier and the liveness rule as tables, the Reasoner ladder and its cooldown, the Router fallback and loop guard, install name validation, recipes, check-before and approval, the process runner's timeout and process-group kill, and crash-point restarts against the journal. Telegram payloads are tested against fixtures. The Expert's guarantees are protected the same way: the argument list of each adapter for a first and a resumed turn, as a table; the ladder with fake rungs (it stays on the rung that answered, resumes within a provider, hands off across providers, skips a cooled-down rung and reports when no rung answers); an answer outside the schema or the scope is never returned; a page is served only for a granted host, and a redirect is checked the same way; a duplicate `/expert` opens one conversation and one topic; and each crash point after `/expert` opens no second topic and runs no turn twice. Admin mode's guarantees are protected the same way, with fakes for the ports and harmless commands through `CommandRunner`: authorization on every turn and tap, refusal of a command that cannot be shown exactly, one run per approval, expiry, the timeout kill, void and unknown after a restart, and an issued command with no recorded result never run again. The check that needs a real Shikiru engine is the contract job of CI; anything that needs a real chat, host or agent CLI the owner does by hand.

## Known limits

1. **Classification from text.** A `decision_required` signal costs a model call and can be misrouted. That is bounded by "unsure means product", by approval before any host change, and by reviewing verdicts.
2. **Models run outside Shikiru.** The Reasoner makes a few cheap calls. The Expert's calls are neither few nor cheap: they read repositories. Both are logged by the Operator, not in Shikiru's ledger.
3. **Typed install recipes.** Only the user-level package managers listed in the [README](../README.md#install-approval) are covered; system managers that need `sudo` are forwarded as instructions.
4. **The PO approves what code built.** Outside admin mode the approval shows commands built from validated names, not a review of model-written shell. In admin mode an admin approves model-written text, shown in full ([Admin mode](#admin-mode)).
5. **Retries may fail.** Shikiru retries within its own budgets before it escalates, and the loop guard bounds the Operator's own retries.
6. **Tasks of one plan are submitted together.** The Expert plans across components, but nothing orders the tasks: Shikiru runs them independently.
7. **A stale engine environment.** An engine keeps the environment it was started with, so a tool installed into a new directory may stay invisible to its agents until the engine restarts. The success message gives the full path.
8. **Escalation text leaves the host.** Questions go to Telegram automatically, and *Details* sends more of the packet on request. Packets can contain project data; the PO decides what the chat may hold by choosing the bot and its owners.
9. **One host, one channel.** Not highly available. A lost Telegram acknowledgement can produce a duplicate message, which carries its reference.
10. **A clean stop is judged by time.** Shikiru does not record who stopped the engine, so a stop is respected only after `stop_grace_min` with the Operator running. A project the PO stopped while the Operator was down is started again.
11. **An unmerged pull request may cost one retry.** Shikiru raises `integration_blocked` when a PR waits beyond its budget; the first retry just waits again, and the loop guard forwards the second.
12. **A Codex rung is not confined to the scope.** It can read any file the user can. It has no way to send what it reads anywhere except to a granted host and to the PO's chat.
13. **A granted host is trusted.** A page of a granted host can carry text that steers the agent, and a request to a granted host can carry data out in its URL.
14. **Agent sessions stay in the agent's own store.** Deleting a conversation deletes the Operator's data; the session files the CLIs keep under their own directories are not touched.
15. **Admin commands have the service user's host access.** An approved command may make persistent host changes and activate host services; there is no disposable sandbox or writable-path allowlist. The Operator does not enforce a `sudo` ban: a command that needs a password fails, but a service user with passwordless `sudo` gives an approved command root, which `doctor` reports. Whether the service user may use `sudo` is the Operator's host configuration. An approved command can damage or disclose any data the service user can access.
16. **Admin topics are readable by the group.** Members of a shared group can read proposals and their output; only listed admins can approve.
17. **Unknown secrets reach the chat.** Only the secret values the Operator loaded are hidden. A secret the Expert reads from a repository and puts into a command or its output is shown.
18. **File contents are not screened.** Attachments and rendered pixels are not searched for secrets; the SVG source is screened before rendering. An attachment reaches the provider of the Expert and, through a submitted task, the agents of Shikiru, and members of a shared group see both.
19. **Task files are kept.** The copies under `task_files/` are never deleted.
20. **Albums are turns.** Telegram delivers each file of an album as its own message, so each is a turn.
21. **The Expert chooses a task's files.** It can leave out one the task needs, and the tasks of an answer that asks for a sketch cannot name that sketch. The PO sees the names before *Submit all*.
22. **A tool cannot act on Shikiru's questions or tasks.** It cannot hold back an escalation's message, or pause, resume, cancel or prioritize a task, and it does not learn the outcome of a task it proposed. It has one topic and no files.
23. **Tool items can be missed.** A notice the tool forgets while the Operator is down is never shown, and a question closed because its tool was removed from the config is not shown again when the tool returns.
24. **Going back past tools.** A version without tools refuses a config with `[tools]`. With that table removed it starts and closes the open tool signals, but it cannot process a reply to an old tool message. No schema number guards this.
25. **The agy hook fails open.** An agy hook that times out, crashes or prints invalid output lets the call run with no permission rule for web search, and subagents were observed to start despite one, so injected text could send readable local files out. The `permissions.deny` rules cover `write_file(*)`, `read_url(*)` and `execute_url(*)` only (`command(*)` too on a Reasoner rung); everything else depends on the hook, and a failing hook leaves it unguarded. On an Expert rung that includes shell commands, because the hook lets `ls`, `grep` and `find` run.
26. **agy stores conversations outside the Operator, removed on a best-effort basis.** Each call creates a conversation under `~/.gemini/antigravity-cli/`. Reasoner conversations are removed after each call. Expert conversations are removed when the Operator's conversation ends, and when a turn drops its session (a withheld or refused answer) or replaces the stored one (another provider or a new session id), in each case with `agy conversations clean --yes <id>` and no visible effect if the clean fails or times out. A crash before the clean, a failed clean, or a session that never reached the journal can still be left behind.
27. **agy reads the user's own settings and MCP servers.** A hook that denies `call_mcp_tool` covers them only while the hook works.
