"""The ports: what the core asks of the outside world.

The core and the extensions depend on these protocols only. Adapters implement them, and
bootstrap.py is the one place that chooses an implementation. A port fails with one of the typed
exceptions below; only the Router turns such a failure into a Forward.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime  # noqa: TC003 -- pydantic reads the annotations at runtime
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict, PositiveInt

from shikiri_yaku.domain.classification import Classifier
from shikiri_yaku.domain.place import Place  # noqa: TC001 -- pydantic reads it at runtime

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from contextlib import AbstractAsyncContextManager
    from pathlib import Path

    from shikiri_yaku.domain.classification import Assessment, Classification, InstallProposal
    from shikiri_yaku.domain.expert import ExpertRequest, ExpertResult
    from shikiri_yaku.domain.inbound import Batch, Inbound, Received
    from shikiri_yaku.domain.loop_guard import AutoOp, Cause, Granted, Refused
    from shikiri_yaku.domain.outbound import Purpose
    from shikiri_yaku.domain.outcome import Forward
    from shikiri_yaku.domain.recipes import InstallOpPayload, InstallPlan
    from shikiri_yaku.domain.schedule import Awaiting, Parked
    from shikiri_yaku.domain.signal import (
        Closing,
        Kind,
        Lifecycle,
        LifecycleState,
        Resolved,
        Signal,
        TaskCancelled,
    )

__all__ = [
    "BLOCK_SEPARATOR",
    "INSTALL_APPROVED",
    "INSTALL_DECLINED",
    "INSTALL_EXPIRED",
    "INSTALL_FAILED",
    "INSTALL_INTENDED",
    "INSTALL_ISSUED",
    "INSTALL_VOID",
    "TASK_CANCELLED_REASON",
    "Ack",
    "AckStatus",
    "ActionLog",
    "AgentOption",
    "AssessmentDeadline",
    "AttemptState",
    "Button",
    "Channel",
    "ChannelCheck",
    "ChannelError",
    "ChannelProtocolError",
    "ChannelRefusedError",
    "ChannelRepairError",
    "ChannelStartupError",
    "ChannelUnavailableError",
    "CheckLine",
    "Choice",
    "Classifier",
    "Clock",
    "CommandError",
    "CommandResult",
    "CommandRunner",
    "CompletedEscalation",
    "CompositionError",
    "Copies",
    "Deleter",
    "DispatchLog",
    "DoctorCheck",
    "DoctorReport",
    "Editor",
    "EngineStatus",
    "EscalationRecord",
    "EscalationResolution",
    "EscalationStatus",
    "EscalationView",
    "EventJournal",
    "EventKinds",
    "Forwarder",
    "Guard",
    "HostLock",
    "HostObservation",
    "InboundLog",
    "Inbox",
    "InstallApprovalRenderer",
    "InstallClaim",
    "InstallFacts",
    "InstallFiles",
    "InstallLog",
    "InstallOp",
    "InstallPreparer",
    "InstallProposalLog",
    "InstallReaskLog",
    "InstallReconcileLog",
    "InstallReplyHandler",
    "InstallRunLog",
    "InstallRunner",
    "InstallToolCheck",
    "LifecycleJournal",
    "LivenessJournal",
    "Message",
    "Notifier",
    "Outbox",
    "Pending",
    "PendingInstall",
    "PlaceGoneError",
    "Places",
    "QuotaWindow",
    "Reasoner",
    "ReasonerError",
    "ReasonerRung",
    "ReconcileLog",
    "RecordedResolution",
    "Replacements",
    "ReplyLog",
    "ReplyOrigin",
    "Reporter",
    "Reshower",
    "ResolutionKind",
    "ResolvePayload",
    "RetryAttempt",
    "RetryLog",
    "Rooms",
    "RoutingLog",
    "RungState",
    "RungStates",
    "ScheduleLog",
    "SecretLog",
    "Sender",
    "SharedChat",
    "ShikiruClient",
    "ShikiruError",
    "ShikiruEvent",
    "ShikiruLinkDownError",
    "ShikiruProtocolError",
    "ShikiruRejectedError",
    "ShikiruTask",
    "SignalLog",
    "SignalNumbers",
    "StartAttempt",
    "StartLog",
    "StatsLog",
    "SubmitLog",
    "SubmitMode",
    "SubmitOp",
    "SubmitPayload",
    "SubmitStatus",
    "TaskDetail",
    "TaskRequest",
    "TaskStatus",
    "Tool",
    "ToolChoice",
    "ToolContext",
    "ToolDownError",
    "ToolError",
    "ToolItem",
    "ToolRefusedError",
    "Unsettled",
    "UnsettledStart",
    "WaitAttempt",
    "WaitLog",
    "WakeTarget",
    "escalation_choices",
    "join_blocks",
    "text_room",
]

INSTALL_APPROVED: Final = "approved"
INSTALL_DECLINED: Final = "declined"
INSTALL_EXPIRED: Final = "expired"
INSTALL_FAILED: Final = "failed"
INSTALL_INTENDED: Final = "intended"
INSTALL_ISSUED: Final = "issued"
INSTALL_VOID: Final = "void"
# keep: the failure reason of an install that a cancelled task left unrun
TASK_CANCELLED_REASON: Final = "task cancelled"


class _ShikiruPayload(BaseModel):
    """A payload of Shikiru's MCP server.

    Only the fields the Operator reads are declared, and none has a default: a declared field that
    is missing or has the wrong type fails as a ShikiruProtocolError. Fields Shikiru adds are
    ignored, so Shikiru can grow without breaking the Operator.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)


class QuotaWindow(_ShikiruPayload):
    name: str
    used_pct: float
    resets_at: datetime | None


class EngineStatus(_ShikiruPayload):
    engine_up: bool
    quotas: dict[str, list[QuotaWindow]]


class ShikiruEvent(_ShikiruPayload):
    """One event of a project's log; `kind` stays text because Shikiru adds kinds."""

    id: int
    ts: datetime
    task_id: str | None
    kind: str
    message: str
    data: dict[str, Any]


class EventKinds:
    """Event kinds the Operator acts on. Shikiru adds kinds, so these are text."""

    ESCALATION: Final = "escalation"
    ESCALATION_RESOLVED: Final = "escalation_resolved"
    TASK_DONE: Final = "task_done"
    TASK_CANCELLED: Final = "task_cancelled"
    PR_OPENED: Final = "pr_opened"
    PR_WITHDRAWN: Final = "pr_withdrawn"
    ENGINE_STARTED: Final = "engine_started"
    ENGINE_STOPPED: Final = "engine_stopped"


class EscalationStatus:
    """Escalation states the Operator acts on. Shikiru may add more, so these are text."""

    OPEN: Final = "open"
    RESOLVED: Final = "resolved"


class ResolutionKind:
    """Resolutions `resolve_escalation` takes. Shikiru may add kinds."""

    ANSWER: Final = "answer"
    RETRY: Final = "retry"
    ACCEPT: Final = "accept"
    CANCEL: Final = "cancel"


class AckStatus:
    """Answers of Shikiru to a command. Shikiru may add more, so these are text."""

    DONE: Final = "done"
    REJECTED: Final = "rejected"
    QUEUED: Final = "queued"


class Ack(_ShikiruPayload):
    """Shikiru's acknowledgement of a command; `id` is the command id the events carry."""

    id: int
    status: str
    result: dict[str, Any] | None
    message: str | None

    @property
    def task_id(self) -> str | None:
        """The task a submit created or will create; None for any other command."""
        value = (self.result or {}).get("task_id")
        return value if isinstance(value, str) else None


class EscalationRecord(_ShikiruPayload):
    id: str
    task_id: str
    reason: str
    headline: str
    status: str
    resolution: str | None

    def resolved_as(self, kind: str) -> bool:
        """Whether Shikiru resolved the escalation as `kind`, with or without its text."""
        stored = self.resolution
        return stored is not None and (stored == kind or stored.startswith(f"{kind} "))


class AgentOption(_ShikiruPayload):
    label: str
    consequences: str
    recommended: bool
    needs_input: bool


class EscalationResolution(_ShikiruPayload):
    kind: str
    consequences: str
    recommended: bool


class EscalationView(_ShikiruPayload):
    """An escalation with the decision fields Shikiru parses from its packet."""

    escalation: EscalationRecord
    packet: str | None
    question: str | None
    agent_options: list[AgentOption]
    resolutions: list[EscalationResolution]


class TaskStatus:
    """Task statuses the Operator acts on. Shikiru may add more, so these are text."""

    QUEUED: Final = "queued"
    RUNNING: Final = "running"
    INTEGRATING: Final = "integrating"
    ESCALATED: Final = "escalated"
    DONE: Final = "done"
    CANCELLED: Final = "cancelled"
    ACTIVE: Final = frozenset({QUEUED, RUNNING, INTEGRATING, ESCALATED})


class ShikiruTask(_ShikiruPayload):
    id: str
    parent_id: str | None
    status: str
    title: str


class TaskDetail(_ShikiruPayload):
    task: ShikiruTask


class DoctorCheck(_ShikiruPayload):
    name: str
    ok: bool
    detail: str


class DoctorReport(_ShikiruPayload):
    checks: list[DoctorCheck]


@dataclass(frozen=True, slots=True)
class TaskRequest:
    component: str
    request: str


@dataclass(frozen=True, slots=True)
class ToolChoice:
    key: str
    label: str
    consequences: str = ""
    recommended: bool = False
    needs_text: bool = False
    confirm: bool = False
    task: TaskRequest | None = None


@dataclass(frozen=True, slots=True)
class ToolItem:
    id: str
    title: str
    body: str
    choices: tuple[ToolChoice, ...] = ()


class Tool(Protocol):
    async def run(self) -> None: ...

    async def probe(self) -> None: ...

    async def items(self) -> Sequence[ToolItem]: ...

    async def act(self, item_id: str, choice: str, text: str | None, delivery_id: str) -> str:
        del item_id, choice, text, delivery_id
        raise NotImplementedError

    async def command(self, text: str, delivery_id: str) -> str:
        del text, delivery_id
        raise NotImplementedError


class OpenEscalations(Protocol):
    async def list_escalations(self) -> list[EscalationView]: ...


@dataclass(frozen=True, slots=True)
class ToolContext:
    clock: Clock
    components: Mapping[str, OpenEscalations]


class ToolError(Exception):
    """A tool call failed."""


class ToolDownError(ToolError):
    """The tool is unreachable and nothing was sent."""


class ToolRefusedError(ToolError):
    """The tool refused the request; the exception text gives its reason."""


class ShikiruClient(Protocol):
    """One project's Shikiru, reached through its MCP link.

    Every verb raises ShikiruLinkDownError while the link is down, ShikiruRejectedError when
    Shikiru answers with a tool error, and ShikiruProtocolError for a result it cannot read. A
    command Shikiru acknowledges as `rejected` raises ShikiruRejectedError with Shikiru's message;
    `done` and `queued` come back as the Ack.
    """

    @property
    def linked(self) -> bool: ...

    async def wait_for_events(self, since_id: int, timeout_s: float) -> list[ShikiruEvent]: ...

    async def status(self) -> EngineStatus: ...

    async def list_escalations(self) -> list[EscalationView]: ...

    async def get_escalation(self, escalation_id: str) -> EscalationView | None: ...

    async def list_tasks(self, statuses: Sequence[str] | None = None) -> list[ShikiruTask]: ...

    async def get_task(self, task_id: str) -> TaskDetail | None: ...

    async def resolve_escalation(
        self, escalation_id: str, kind: str, text: str | None = None
    ) -> Ack: ...

    async def submit_task(self, request: str, mode: str | None = None) -> Ack: ...

    async def start_engine(self) -> None:
        """Run the project's `shikiru start`; the caller confirms with `status().engine_up`.

        Raises ShikiruRejectedError when the command exits nonzero and CommandError when it
        cannot be run to its end.
        """

    async def doctor(self) -> list[DoctorCheck]:
        """Return the checks that did not pass; an empty list when all of them passed.

        `shikiru doctor` exits nonzero when a check fails, so only a missing report is an error:
        ShikiruProtocolError. CommandError when the command cannot be run to its end.
        """
        ...


class EventJournal(Protocol):
    """What an event source keeps in the journal."""

    def last_event_id(self, project: str) -> int | None:
        """Return the project's cursor, or None until its first sync is recorded."""
        ...

    def record_batch(
        self,
        project: str,
        changes: Sequence[Signal | Closing | Resolved | TaskCancelled],
        last_event_id: int,
        lifecycle: Lifecycle | None,
        now: datetime,
        *,
        respected_stop_id: int | None = None,
    ) -> None:
        """Apply the changes in order, move the cursor, save the respected stop; all or nothing."""
        ...


class LifecycleJournal(Protocol):
    """What the liveness source reads and saves in the journal."""

    def state(self, project: str) -> LifecycleState | None:
        """Return the project's cursor facts, or None until its first sync is recorded."""
        ...

    def respect_stop(self, project: str, event_id: int) -> None:
        """Remember a clean stop that was respected, so it never triggers a restart."""
        ...


class SignalLog(Protocol):
    """Where a source opens and closes its signals; opening a known id changes nothing."""

    def open(self, signal: Signal, now: datetime) -> None: ...

    def has_open(self, project: str, kind: Kind, reason: str | None = None) -> bool: ...

    def close(self, closing: Closing, now: datetime) -> None: ...


class SignalNumbers(Protocol):
    """The number the journal gave a signal, which a handler puts in the message it sends."""

    def number_of(self, signal: Signal) -> int | None: ...


@dataclass(frozen=True, slots=True)
class HostObservation:
    """The Reasoner's prompt lines and typed managers observed by the read-only host probe."""

    prompt: tuple[str, ...]
    managers: frozenset[str]


class InstallFacts(Protocol):
    """The current read-only host observation used to validate an install manager."""

    async def collect(self) -> HostObservation: ...


class InstallToolCheck(Protocol):
    """The login-shell `command -v` check for one validated executable name."""

    async def find(self, tool: str) -> str | None: ...


class InstallPreparer(Protocol):
    """The validated plan, or a refusal to route back to Product, before any op is stored."""

    async def prepare(self, signal: Signal) -> InstallPlan | Forward: ...


class InstallApprovalRenderer(Protocol):
    """Render the Install approval buttons from one stored op and its validated payload."""

    def render(self, op_id: int, payload: InstallOpPayload) -> Message: ...


@dataclass(frozen=True, slots=True)
class InstallOp:
    """One install operation as read from the journal, including its creation time."""

    id: int
    identity: str
    project: str
    task_id: str | None
    reason: str | None
    payload: InstallOpPayload
    state: str
    created_at: datetime
    failure_reason: str | None = None


class InstallLog(Protocol):
    """The journal operations the Install action needs before the PO approves anything."""

    def get_install(self, identity: str) -> InstallOp | None: ...

    def intend_install(
        self,
        identity: str,
        signal: Signal,
        payload: InstallOpPayload,
        now: datetime,
    ) -> InstallOp: ...

    def install_op(self, op_id: int) -> InstallOp | None: ...

    def approve_install(self, op_id: int, number: int, now: datetime) -> bool: ...

    def decline_install(self, op_id: int, number: int, now: datetime) -> bool: ...

    def expire_install(self, op_id: int, number: int, now: datetime) -> bool: ...

    def void_install(self, op_id: int, number: int, now: datetime) -> bool: ...


class InstallReaskLog(Protocol):
    """The journal steps of asking the PO again after a failed check.

    The new op is intended before its approval is queued; the old op is voided only after that,
    so a crash between the two leaves the old op issued for the next start to ask again.
    """

    def intend_install(
        self,
        identity: str,
        signal: Signal,
        payload: InstallOpPayload,
        now: datetime,
    ) -> InstallOp: ...

    def void_issued(self, op_id: int, now: datetime) -> bool: ...


@dataclass(frozen=True, slots=True)
class InstallClaim:
    """An approved install op taken for its run, with the signal it answers and its suggestion."""

    op: InstallOp
    signal: Signal
    suggestion: str


class InstallFiles(Protocol):
    """The files of an install run: a scratch directory outside every repository, and the output.

    `save_output` writes the run's output for the op and returns the path the journal records.
    """

    def scratch_dir(self) -> Path: ...

    def save_output(self, op_id: int, text: str) -> str: ...


class InstallRunLog(Protocol):
    """The journal steps of an install run: claimed, then one outcome.

    A claim returns None, and voids an approved op, when its escalation is no longer forwarded.
    An acknowledged op stays issued until the `escalation_resolved` event that names its command
    confirms it, as it does for a reply's resolve. `final_line` is the line the signal ends with.
    `fail` takes no output path when nothing ran, as for a stored list that is refused.
    """

    def claim(self, op_id: int, now: datetime) -> InstallClaim | None: ...

    def acknowledge(
        self, op_id: int, ack: Ack, output_path: str | None, final_line: str, now: datetime
    ) -> None: ...

    def fail(self, op_id: int, output_path: str | None, now: datetime) -> bool: ...

    def check_failed(self, op_id: int, now: datetime) -> None: ...


@dataclass(frozen=True, slots=True)
class PendingInstall:
    """An install op a run has not settled: `approved`, or `issued` with its acknowledgement."""

    op: InstallOp
    signal: Signal
    ack: Ack | None
    since: datetime
    resolved_command_id: str | None
    rejection: str | None


class InstallReconcileLog(Protocol):
    """The journal steps of settling an install a restart found unsettled.

    `unsettled_op` reads one op again, so a decision never acts on an earlier snapshot.
    """

    def unsettled(self) -> list[PendingInstall]: ...

    def unsettled_op(self, op_id: int) -> PendingInstall | None: ...

    def acknowledge(self, op_id: int, ack: Ack, final_line: str, now: datetime) -> None: ...

    def record_rejection(self, op_id: int, reason: str, now: datetime) -> bool: ...

    def confirm(self, op_id: int, final_line: str, now: datetime) -> bool: ...

    def void_approved(self, op_id: int, now: datetime) -> bool: ...

    def void(self, op_id: int, now: datetime) -> bool: ...

    def fail(self, op_id: int, now: datetime) -> bool: ...

    def check_failed(self, op_id: int, now: datetime) -> None: ...


class InstallRunner(Protocol):
    """Starts the run of an approved install op; the run goes on in a task of its own.

    The reply that approves the op returns at once, so the serial inbound loop never waits for a
    host command. `running` says whether a run of the op has been started and not yet settled.
    """

    def start(self, op_id: int) -> None: ...

    def running(self, op_id: int) -> bool: ...


class ActionLog(Protocol):
    """The automatic actions the loop guard counts and records."""

    def times(
        self, kind: str, project: str, cause: Cause | None, since: datetime | None
    ) -> list[datetime]:
        """Return when ops of the kind were journaled after `since` (all if None), oldest first.

        With a cause only the ops of that task and reason count; without one, the whole project.
        """
        ...

    def record(self, op: AutoOp, now: datetime) -> int:
        """Journal the op before it happens and return its id; the identity must be new."""
        ...


class Guard(Protocol):
    """The loop guard as the actions see it: an automatic action asks before it runs."""

    def retry(self, project: str, task_id: str | None, reason: str) -> Granted | Refused: ...

    def restart(self, project: str) -> Granted | Refused: ...


class ScheduleLog(Protocol):
    """What the Scheduler reads and writes in the journal."""

    def due_parked(self, now: datetime) -> list[Parked]: ...

    def claim(self, number: int, now: datetime) -> bool:
        """Take a parked signal for dispatch; exactly one caller gets True."""
        ...

    def awaiting_answer(self) -> list[Awaiting]: ...

    def schedule_reminder(
        self, awaiting: Awaiting, occurrence: int, message: Message, now: datetime
    ) -> None:
        """Queue one reminder per signal and occurrence; an occurrence seen before queues none."""
        ...


class RoutingLog(Protocol):
    """What the Router writes in the journal about one signal's handling.

    Every move is conditional on the state the Router expects, so a signal is handled once.
    """

    def begin(
        self,
        number: int,
        classification: Classification | None,
        handler: str | None,
        now: datetime,
    ) -> bool:
        """Take a new signal for handling and store its classification and handler.

        False means the signal is no longer new. The classification is None when classifying failed,
        and the handler is None when no handler is registered for the category.
        """
        ...

    def suggestion(self, number: int) -> str:
        """Return the note stored with the signal's classification, or an empty text."""
        ...

    def requeue(self, number: int, now: datetime) -> None:
        """Give a signal back to the dispatcher, because its forward could not be delivered."""
        ...

    def resolve(self, number: int, note: str, now: datetime) -> None: ...

    def forwarded(self, number: int, note: str, now: datetime) -> None: ...

    def informed(self, number: int, note: str, now: datetime) -> None:
        """Close a signal whose message only informed the PO, when the message is sent."""
        ...

    def park(self, number: int, wake_at: datetime, note: str, now: datetime) -> None: ...


class InstallProposalLog(Protocol):
    """The classification proposal the Install action reads by the signal's stable id."""

    def install_proposal(self, signal_id: str) -> InstallProposal | None: ...


class DispatchLog(Protocol):
    """What the Dispatcher reads in the journal."""

    def recover(self, now: datetime) -> int:
        """Put every signal left in `handling` back to `new`; return how many."""
        ...

    def new_signals(self) -> list[tuple[int, Signal]]:
        """Return the signals in state `new` with their numbers, oldest first."""
        ...


class Forwarder(Protocol):
    """The product fallback: puts a signal in front of the PO.

    `number` is the signal's journal number, its reference `S<number>`. `note` says what was tried
    and why it stopped. `suggestion` is the note of the classification, the Reasoner's suggestion
    or its failure, which is model-written and shown as such. The result is True when the message
    only informs, so the signal closes with it and does not wait for an answer. `standing` says the
    message is about something that stays true, so its copy keeps Stop reminders.
    """

    async def forward(
        self,
        number: int,
        signal: Signal,
        note: str,
        suggestion: str,
        *,
        standing: bool,
    ) -> bool: ...


class WakeTarget(Protocol):
    """Where a woken signal goes: the Router runs the handler that parked it."""

    async def wake(self, parked: Parked) -> None: ...


class LivenessJournal(LifecycleJournal, SignalLog, Protocol):
    """Everything the liveness source needs of the journal."""


# keep: the blank line that sets each block of a message off from the next
BLOCK_SEPARATOR: Final = "\n\n"


def join_blocks(*blocks: str) -> str:
    """Join the non-empty blocks of a message, each set off from the next by a blank line."""
    return BLOCK_SEPARATOR.join(block for block in blocks if block)


def text_room(heading: str, max_text: int) -> int:
    """Return how many characters of text fit under this heading in a message of `max_text`."""
    overhead = len(heading) + len(BLOCK_SEPARATOR) if heading else 0
    return max_text - overhead


@dataclass(frozen=True, slots=True)
class Button:
    """An inline button: a tap sends its `data` back, or a link opens its `url`.

    `data` carries numbers only, so it stays short; a button has exactly one of the two.
    """

    label: str
    data: str = ""
    url: str | None = None

    def __post_init__(self) -> None:
        if bool(self.data) == bool(self.url):
            message = "a button takes exactly one of data or url"
            raise ValueError(message)


@dataclass(frozen=True, slots=True)
class Message:
    """What the Channel shows: a heading, a text and the buttons under it.

    The heading comes first, set off from the text by a blank line. The Channel decides how to show
    the heading; the characters the PO reads, which the limit counts, are `shown()`.

    A message that waits for the PO's typed text (`expects_reply`) has no buttons: the Channel
    opens the reply box in its place.

    `reply_to` is the Channel's reference of the message this one answers, so the PO sees which
    command it belongs to. It is stored with the body, so a retry or a restart keeps it.

    `photo` is the absolute path of a picture sent in the message, and `text` is its caption.
    """

    text: str
    buttons: tuple[Button, ...] = ()
    heading: str = ""
    expects_reply: bool = False
    reply_to: str | None = None
    photo: str | None = None

    def __post_init__(self) -> None:
        if self.expects_reply and self.buttons:
            message = "a message takes buttons or a reply, not both"
            raise ValueError(message)

    def shown(self) -> str:
        """Return the characters the PO reads: the heading, a blank line, then the text."""
        return join_blocks(self.heading, self.text)

    def texts(self) -> tuple[str, ...]:
        """Every text the message puts in front of the PO or sends back in a tap or a link."""
        labels = [button.label for button in self.buttons]
        data = [button.data for button in self.buttons if button.data]
        urls = [button.url for button in self.buttons if button.url]
        return (self.heading, self.text, *labels, *data, *urls)


class Sender(Protocol):
    """Sends a message to a place and returns the reference the platform gives it.

    A message the platform refuses for good raises ChannelRefusedError; any other failure raises
    ChannelError and is tried again.
    """

    async def send(self, place: Place, message: Message) -> str: ...


class Editor(Protocol):
    """Shows a sent message in its final state, named by the reference `send` returned."""

    async def edit(self, message_ref: str, message: Message) -> None: ...


class Deleter(Protocol):
    """Deletes a sent message, named by its reference."""

    async def delete(self, message_ref: str) -> None: ...


@dataclass(frozen=True)
class Channel:
    """One connected chat platform: the parts the core uses, and the limits it must respect.

    `max_text` is the longest text a message may carry, and `max_file_bytes` the largest file the
    PO may send. `secrets` are the secret values the platform holds, which no message may show.
    """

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


class Rooms(Protocol):
    """The places a channel opens, one for each Expert conversation, each known by a room id."""

    async def open(self, title: str) -> str:
        """Open a room and return its id; a failure raises ChannelError."""
        ...

    def place(self, room: str) -> Place: ...

    def room_of(self, place: Place) -> str | None:
        """Return the id of the room the place can be, or None; whether it is open is not known."""
        ...

    async def rename(self, room: str, title: str) -> None: ...

    async def delete(self, room: str) -> None:
        """Delete the room and its messages; a room already gone raises PlaceGoneError."""
        ...

    def link(self, room: str) -> str | None: ...


class SharedChat(Protocol):
    """One chat that several instances share, each with its own bot."""

    def is_main(self, place: Place) -> bool:
        """Return whether every instance answers in this place."""
        ...

    async def addressed(self, word: str) -> bool:
        """Return whether the command word names this instance."""
        ...

    async def command_label(self, command: str) -> str:
        """Return the command as addressed to this instance."""
        ...


class ChannelCheck(Protocol):
    """Verifies that the configured channel is ready to serve the Operator."""

    async def verify(self) -> None:
        """Raise ChannelError for a definite failure or ChannelUnavailableError if unverified."""

    async def report(self) -> list[CheckLine]:
        """Return channel-owned static checks and notes for `doctor`."""
        ...


@dataclass(frozen=True, slots=True)
class CheckLine:
    """One channel-owned doctor line; detail is an error, otherwise status is shown."""

    name: str
    status: str = "ok"
    detail: str | None = None


class Places(Protocol):
    """Where a Channel's messages go, and the component a place belongs to.

    The core asks for places by project and kind, and for the component of a place, and never reads
    a place id. `prepare` runs once at start-up, before anything is sent, and raises
    ChannelStartupError if the channel cannot be made ready.
    """

    def for_signal(self, project: str, kind: Kind) -> Sequence[Place]: ...

    def component_of(self, place: Place) -> str | None: ...

    async def prepare(self) -> None: ...


class Inbox(Protocol):
    """What users send to the channel, read after `cursor` for up to `wait_s`.

    Passing a batch's cursor back confirms that the batch is stored. Only then may the channel
    acknowledge it to its platform; until then it delivers it again.

    A transport failure raises ChannelError; an unreadable reply raises ChannelProtocolError.
    """

    async def fetch(self, cursor: str | None, wait_s: float) -> Batch: ...


class InboundLog(Protocol):
    """Inbound events in the journal, kept until Replies has handled them."""

    def cursor(self, channel: str) -> str | None:
        """Return the cursor of the last batch that was journaled, None at first."""
        ...

    def record_batch(
        self, channel: str, events: Sequence[Received], cursor: str, now: datetime
    ) -> None:
        """Store the new events and the cursor, in one transaction.

        Each stored event gets an id no event has had before, greater than all earlier ones. An
        event whose key the channel has delivered before is not stored again, also after its
        conversation is erased. Text that carries a secret form is stored as refused, without its
        text.
        """
        ...

    def pending(self) -> list[Inbound]:
        """Return the stored items not yet handled, oldest first."""
        ...

    def mark_handled(self, event_id: int) -> None: ...


@dataclass(frozen=True, slots=True)
class Pending:
    """A recorded message the sender has not yet seen confirmed."""

    message_id: int
    place: Place
    message: Message
    conversation_id: int | None = None


class Outbox(Protocol):
    """Every message to the PO is recorded here before it is sent.

    One sender drains it: a restart sends what was recorded and not confirmed, and a confirmed
    message is never offered again. A recorded body carries its signal reference (`S41`), so a
    resend after an unconfirmed send is recognizable.
    """

    def queue(
        self,
        number: int | None,
        purpose: Purpose,
        places: Sequence[Place],
        message: Message,
        *,
        key: str,
        now: datetime,
        slot: str | None = None,
        standing: bool = False,
        conversation_id: int | None = None,
    ) -> None:
        """Record the message once per key and place; a key seen before records nothing.

        A message with a slot replaces the older copies of the same slot and place once the
        platform has accepted it. A standing message keeps Stop reminders until the PO
        stops them; the handler that queues it says so, not the kind of its signal.
        """
        ...

    def command_reply_queued(self, key: str) -> bool:
        """Return whether this logical command reply and all of its parts were journaled."""
        ...

    def notice_queued(self, key: str) -> bool:
        """Return whether a message was journaled under this notice key, sent or not."""
        ...

    def settled(self, key: str) -> bool:
        """Return whether the message under this notice key has left the outbox, sent or refused."""
        ...

    def sent(self, key: str) -> bool:
        """Return whether the message under this notice key was accepted by the channel."""
        ...

    def recover_interrupted_drawings(self, message: Message, now: datetime) -> None:
        """Replace unfinished sketch progress with a notice, atomically for each recovery run.

        A drawing is unfinished when its progress message was journaled and no copy of the sketch
        followed it. Retiring pending progress and recording the restart notice share one
        transaction, so a crash leaves the drawing discoverable for the next recovery.
        """
        ...

    def queue_command_reply(
        self,
        places: Sequence[Place],
        parts: Sequence[Message],
        *,
        key: str,
        now: datetime,
        conversation_id: int | None = None,
    ) -> None:
        """Journal a command reply claim and every bounded part atomically, once per update."""
        ...

    def expert_selection(self, item: Inbound) -> Inbound | None:
        """Return the original command for a tap on its recorded selection message."""
        ...

    def pending(self) -> list[Pending]:
        """Return the recorded messages not yet confirmed, oldest first.

        A notice that ends with its signal (a health message) is not returned once that signal has
        closed: it is marked obsolete instead, because the state it reports is over.
        """
        ...

    def pending_message(self, message_id: int) -> Pending | None:
        """Recheck one message for delivery immediately before its send begins."""
        ...

    def confirm(self, message_id: int, message_ref: str) -> None: ...

    def refuse(self, message_id: int, reason: str, *, now: datetime) -> None:
        """Record a refusal for good: the body is dropped and only the reason stays.

        A refused message is never offered again. The PO gets a notice of it, with no content.
        """
        ...


class Copies(Protocol):
    """The journal's record of a sent message, which an edit of it can be refused for.

    Each call is journaled before the platform is asked. False means the journal does not know a
    sent copy at that journal id: then nothing is journaled and nothing is deleted.
    """

    def record_refused_edit(self, message_id: int, reason: str, *, now: datetime) -> None:
        """Keep the reason on the copy and queue the PO a notice; the copy itself stays."""
        ...

    def record_deletion(self, message_id: int, reason: str, *, now: datetime) -> bool:
        """Drop the copy's body, mark its deletion as attempted, and queue the PO a notice."""
        ...

    def confirm_deletion(self, message_id: int) -> None: ...


@dataclass(frozen=True, slots=True)
class SentCopy:
    """A sent copy's journal identity and channel reference."""

    message_id: int
    message_ref: str


@dataclass(frozen=True, slots=True)
class FinalEdit:
    """A journaled edit of one sent copy to its final state."""

    message_id: int
    message_ref: str
    message: Message


class FinalEdits(Protocol):
    """Edits of every copy of a message to its final state, each journaled before the platform.

    `settle` records the final state of all copies of a signal that still show buttons; `to_edit`
    returns the recorded edits not yet confirmed, so a restart finishes them. An edit the platform
    refuses for good is given up and never offered again.
    """

    def unsettled(self) -> list[tuple[int, str]]:
        """Return the signals whose line is not yet shown on every copy, with that line."""
        ...

    def settle_notice(
        self, notice_key: str, message: Message, *, conversation_id: int | None = None
    ) -> None:
        """Record the final state of the copy sent under a notice key, shown to the platform next.

        The copy is edited once it is sent; a copy not yet sent is edited after its send.
        """
        ...

    def settle(self, number: int, line: str) -> None:
        """Record, for each sent copy with buttons, its text with the line added and no buttons.

        A copy already settled to another line is settled again: a standing message reads
        "Reminders stopped" until its signal ends with its own line.
        """
        ...

    def pending_for(self, conversation_id: int) -> bool:
        """Return whether a copy tagged with this conversation still waits for its final edit.

        A copy that the platform refused, or whose edit was given up, does not count.
        """
        ...

    def to_edit(self) -> list[FinalEdit]: ...

    def confirm_edit(self, message_id: int, message: Message) -> None:
        """Mark the copy edited to the message that was sent; a final state settled since waits."""
        ...

    def give_up(self, message_id: int, message: Message, reason: str) -> None:
        """Give up the edit of the message that was refused; a final state settled since waits."""
        ...


class SecretLog(Protocol):
    """Inbound messages that carried a secret, and the attempt to delete each.

    The attempt is journaled before the platform is asked. An attempt the platform refuses is never
    repeated; one that fails for a transient reason goes back to be tried again.
    """

    def to_delete(self) -> list[Inbound]:
        """Return the messages still to delete, oldest first."""
        ...

    def record_deletion(self, event_id: int) -> None: ...

    def defer_deletion(self, event_id: int) -> None: ...

    def confirm_deletion(self, event_id: int) -> None: ...


class Replacements(Protocol):
    """Sent copies that a newer copy has replaced, and their deletion.

    `superseded` lists them, oldest first. Each deletion is journaled before the platform is asked.
    A deletion the platform refuses for good keeps the copy as its final state, with the line that
    says it was replaced and no buttons; one that fails for a transient reason, or was cut short by
    a crash, is tried again.
    """

    def superseded(self) -> list[SentCopy]: ...

    def begin_deletion(self, message_id: int) -> None: ...

    def keep_replaced(self, message_id: int, line: str, reason: str) -> None: ...

    def undo_deletion(self, message_id: int) -> None: ...

    def confirm_deletion(self, message_id: int) -> None: ...


class Reporter(Protocol):
    """Where a fault the journal cannot keep is reported: one line of metadata, never content."""

    def report(self, line: str) -> None: ...


class Expert(Protocol):
    """Runs one turn, raising ExpertError when no rung answers."""

    async def turn(self, request: ExpertRequest) -> ExpertResult: ...


class ExpertRung(Protocol):
    """One provider and model in the Expert ladder."""

    name: str
    provider: str

    async def turn(
        self, request: ExpertRequest, *, session_id: str | None, handoff: str | None
    ) -> ExpertResult: ...

    async def probe(self) -> None: ...


class ExpertError(Exception):
    """An Expert rung or ladder could not produce a usable answer."""

    def __init__(
        self, *args: object, rung_failures: tuple[tuple[str, str], ...] | None = None
    ) -> None:
        super().__init__(*args)
        self.rung_failures = rung_failures


class Downloads(Protocol):
    """Fetches a file the PO attached, by the id the channel gave it.

    A transient failure raises ChannelError and is tried again; ChannelRefusedError means the
    channel will not give the file at all.
    """

    async def fetch(self, file_id: str) -> bytes: ...


class SketchError(Exception):
    """A sketch was not drawn; the message is a fixed reason that carries no output."""


class Sketcher(Protocol):
    """Draws the picture an Expert answer describes and returns the path of the PNG it made."""

    async def draw(self, description: str) -> Path: ...


class Reasoner(Protocol):
    """The Reasoner's one job, `assess_blocker`. Its ladder sits behind this interface.

    `host_facts` are the lines the prompt gives the model about this host. `deadline` represents
    the overall assessment timeout, so the ladder can distinguish its expiry from cancellation.
    Raises ReasonerError when no rung gives a usable answer.
    """

    async def assess_blocker(
        self,
        signal: Signal,
        host_facts: Sequence[str],
        *,
        deadline: AssessmentDeadline | None = None,
    ) -> Assessment: ...


class AssessmentDeadline(Protocol):
    """The assessment deadline reports whether it caused the current task's cancellation."""

    def expired(self) -> bool: ...


class ReasonerRung(Protocol):
    """One rung of the ladder: one agent CLI and model. Raises ReasonerError on failure.

    `host_facts` are the lines the prompt gives the model about this host: OS, package managers.
    """

    name: str

    async def assess_blocker(self, signal: Signal, host_facts: Sequence[str]) -> Assessment: ...

    async def probe(self) -> None:
        """Check that the rung's CLI can be run at all; raises ReasonerError when it cannot."""
        ...


@dataclass(frozen=True, slots=True)
class RungState:
    """One rung as `/status` shows it: its last failure and, while it cools down, until when."""

    name: str
    last_failure: str | None
    cooling_until: datetime | None


class RungStates(Protocol):
    """The state of each rung of the ladder, in ladder order."""

    def rung_states(self) -> Sequence[RungState]: ...


@dataclass(frozen=True, slots=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True, slots=True)
class AdminCommandResult:
    returncode: int | None
    output: str
    cut: bool


class HostLock(Protocol):
    """The lock under which one host command runs at a time, across instances.

    `hold` waits until the lock is free and releases it when the block ends, also when it is
    cancelled while it waits.
    """

    def hold(self) -> AbstractAsyncContextManager[None]: ...


class CommandRunner(Protocol):
    """Runs one stored argument list on this host, for at most `timeout_s`.

    The list runs as given: no shell, and nothing a model wrote. `cwd` is the directory it starts
    in, and `env` is added to this process's environment. Raises CommandError when the command
    cannot be run to its end.
    """

    async def run(
        self,
        argv: Sequence[str],
        *,
        timeout_s: float,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult: ...


class AdminCommandRunner(Protocol):
    """Run an approved command with bounded, redacted output."""

    async def run_admin(
        self,
        argv: Sequence[str],
        *,
        timeout_s: float,
        cwd: Path,
        max_bytes: int,
        secrets: Sequence[str],
    ) -> AdminCommandResult: ...


class ExpertCommandRunner(Protocol):
    """Runs a fixed agent command with its prompt on standard input."""

    async def run(
        self,
        argv: Sequence[str],
        *,
        timeout_s: float,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
    ) -> CommandResult: ...


class Clock(Protocol):
    """The only source of time for the core. Every time it gives is timezone-aware."""

    def now(self) -> datetime: ...

    async def sleep(self, seconds: float) -> None: ...


class ShikiruError(Exception):
    """Base of the Shikiru errors that cross a port; the subclass says what went wrong."""


class ShikiruLinkDownError(ShikiruError):
    """The MCP link to a project is down, or Shikiru does not answer on it."""


class ShikiruRejectedError(ShikiruError):
    """Shikiru refused a command; its own message says why."""


class ShikiruProtocolError(ShikiruError):
    """Shikiru answered in a shape the Operator does not understand."""


class ChannelError(Exception):
    """A channel operation failed; it may be tried again."""


class ChannelUnavailableError(ChannelError):
    """The channel gave no usable answer, so a check of it could not be made.

    No reply, a refused call and a reply in another shape all qualify. A start is not refused on
    it, because the channel may only be unavailable for the moment; a definite refusal is a plain
    ChannelError.
    """


class ChannelProtocolError(ChannelError):
    """The platform answered in a shape the Channel does not read; retrying alone will not help."""


class ChannelRefusedError(Exception):
    """The platform will never take this message, however often it is sent.

    The text is the reason. It is not a ChannelError, so a sender never retries it.
    """


# keep: the reason a refused message keeps when the place it names no longer exists
PLACE_GONE_REASON: Final = "place_gone"


class PlaceGoneError(ChannelRefusedError):
    """The place a message names no longer exists, so no message can reach it."""


class ChannelRepairError(Exception):
    """A channel refuses a change to its recorded state, because the state does not allow it.

    The text is the reason. The command line prints it and changes nothing.
    """


class ChannelStartupError(Exception):
    """A channel cannot be made ready at start-up, and the service must not run without it.

    The text is the reason and says what the PO has to inspect. The service stops on it.
    """


class ReasonerError(Exception):
    """No rung of the Reasoner's ladder gave a usable answer."""


class CommandError(Exception):
    """A host command could not be run to its end: it did not start, or it timed out.

    `output` is what the command printed before it was stopped, stdout then stderr. It is empty
    when the command never started.
    """

    def __init__(self, message: str, *, output: str = "") -> None:
        super().__init__(message)
        self.output = output


class CompositionError(Exception):
    """An instance cannot be wired, because its journal cannot be opened or used at startup."""


@dataclass(frozen=True, slots=True)
class Choice:
    number: int
    value: AgentOption | EscalationResolution


def escalation_choices(view: EscalationView) -> list[Choice]:
    """Assign numbers to options then resolutions, retaining gaps for unsupported kinds."""
    options = [Choice(number, value) for number, value in enumerate(view.agent_options, start=1)]
    known = {
        ResolutionKind.ANSWER,
        ResolutionKind.RETRY,
        ResolutionKind.ACCEPT,
        ResolutionKind.CANCEL,
    }
    return options + [
        Choice(number, value)
        for number, value in enumerate(view.resolutions, start=len(options) + 1)
        if value.kind in known
    ]


class ResolvePayload(BaseModel):
    """The stored command arguments; issuance reads these rather than rebuilding a choice.

    `label` is what the PO chose, as the Operator says it again to a later answer.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    number: PositiveInt
    project: str
    task_id: str | None
    reason: str
    escalation_id: str
    kind: str
    text: str | None
    label: str


@dataclass(frozen=True, slots=True)
class ReplyOrigin:
    number: int
    signal: Signal
    purpose: Purpose
    message: Message
    key: str | None
    place: Place
    suggestion: str = ""


class InstallReplyHandler(Protocol):
    """Handle an already origin-bound Install or Decline tap for a stored approval."""

    async def handle(
        self,
        item: Inbound,
        origin: ReplyOrigin,
        *,
        verb: Literal["i", "x"],
        op_id: int,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class RecordedResolution:
    """A resolution Shikiru confirmed: the label the PO chose and when that was journaled."""

    label: str
    at: datetime


class ReplyLog(Protocol):
    """Bind resolve ops to their origin and issue each resolve once; confirm by observation."""

    def origin(self, channel: str, message_ref: str) -> ReplyOrigin | None: ...

    def sent_message(self, channel: str, message_ref: str) -> Message | None:
        """Return the body of the channel's sent message, or None if none is journaled."""
        ...

    def recorded_resolution(self, number: int) -> RecordedResolution | None:
        """Return the resolution Shikiru confirmed for the signal, or None when there is none."""
        ...

    def intend_resolve(self, event_id: int, payload: ResolvePayload, now: datetime) -> int | None:
        """Keep the first payload; a secret is refused with sanitized metadata and returns None."""
        ...

    def approve_resolve(self, op_id: int, number: int, now: datetime) -> bool:
        """Approve a stored accept/cancel for the originating signal before it can be claimed."""
        ...

    def claim_resolve(self, op_id: int, now: datetime) -> ResolvePayload | None:
        """Claim the stored payload once; accept/cancel require durable approval."""
        ...

    def acknowledge_resolve(self, op_id: int, ack: Ack, now: datetime) -> None:
        """Save the acknowledgement and command id without confirming the op."""
        ...

    def reject_resolve(self, op_id: int, now: datetime) -> bool:
        """Fail an issued op that Shikiru refused; return whether it was still issued."""
        ...

    def stop_notice(self, number: int, now: datetime) -> None:
        """Silence the reminders of a standing signal's message (its *Stop reminders* tap)."""
        ...


@dataclass(frozen=True, slots=True)
class Unsettled:
    """An issued resolve no event has confirmed; `since` is when it last changed."""

    op_id: int
    payload: ResolvePayload
    signal: Signal
    ack: Ack | None
    since: datetime


class ReconcileLog(Protocol):
    """The issued resolves to reconcile by observation."""

    def unsettled(self) -> list[Unsettled]: ...

    def confirm(self, op_id: int, now: datetime) -> bool:
        """Confirm an issued op whose escalation is seen resolved as asked."""
        ...

    def fail(self, op_id: int, now: datetime, *, question_shown: bool = False) -> bool:
        """Fail an issued op; a re-shown question also settles signal replay to forwarded."""
        ...


class RetryLog(Protocol):
    """Automatic retries, journaled as resolve ops so the events and the reconciler settle them."""

    def existing(self, signal: Signal) -> RetryAttempt | None:
        """Find the signal-keyed retry, if this signal already caused one."""
        ...

    def issue(self, signal: Signal, escalation_id: str, now: datetime) -> int | None:
        """Journal the retry as issued before Shikiru is called; None if already journaled."""
        ...

    def acknowledge(self, op_id: int, ack: Ack, now: datetime) -> None:
        """Save the acknowledgement and command id of a retry Shikiru accepted."""
        ...

    def reject(self, op_id: int, now: datetime) -> None:
        """Fail a retry Shikiru refused."""
        ...


class AttemptState:
    """States of an automatic attempt, a retry or an engine start, as text."""

    ISSUED: Final = "issued"
    CONFIRMED: Final = "confirmed"
    FAILED: Final = "failed"


@dataclass(frozen=True, slots=True)
class RetryAttempt:
    """The journal state of a retry already keyed to a signal."""

    state: str


class Notifier(Protocol):
    """Queues an informational message about a signal, once per key.

    A notice is not a question, so it has no signal number. The key names what the notice is
    about, so a handler that runs again sends nothing twice.
    """

    def tell(self, signal: Signal, text: str, key: str) -> None: ...


@dataclass(frozen=True, slots=True)
class WaitAttempt:
    """The quota wait journaled for a signal: when it is due."""

    wake_at: datetime


class WaitLog(Protocol):
    """Quota waits, journaled as wait ops so the op, not memory, says when a signal is due."""

    def existing(self, signal: Signal) -> WaitAttempt | None:
        """Find the wait journaled for this signal, if it parked before."""
        ...

    def record(self, signal: Signal, wake_at: datetime, now: datetime) -> None:
        """Journal the wait before the signal parks; recording it again changes nothing."""
        ...

    def finish(self, signal: Signal, now: datetime) -> None:
        """Mark the wait over once its wake-up is being handled."""
        ...


@dataclass(frozen=True, slots=True)
class StartAttempt:
    """The journal state of an engine start already keyed to a signal."""

    state: str


@dataclass(frozen=True, slots=True)
class UnsettledStart:
    """An engine start issued and not settled; `since` is when it was issued."""

    signal: Signal
    since: datetime


class StartLog(Protocol):
    """Engine starts, journaled as start ops before Shikiru's `start` runs."""

    def existing(self, signal: Signal) -> StartAttempt | None:
        """Find the start already journaled for this signal, if any."""
        ...

    def issue(self, signal: Signal, now: datetime) -> None:
        """Journal the start as issued before Shikiru is called; a start already journaled stays."""
        ...

    def confirm(self, signal: Signal, now: datetime) -> None:
        """Mark a start confirmed once the engine is seen up."""
        ...

    def fail(self, signal: Signal, now: datetime) -> None:
        """Mark a start failed once the engine did not come up in time."""
        ...

    def unsettled(self) -> list[UnsettledStart]:
        """Return the starts issued and not yet confirmed or failed."""
        ...


class SubmitMode:
    """Task modes Shikiru takes. Shikiru may add more, so these are text."""

    IMPLEMENT: Final = "implement"
    PLAN: Final = "plan"


class SubmitStatus:
    """States of a submit op, as text: ports cannot import the journal's enum."""

    INTENDED: Final = "intended"
    ISSUED: Final = "issued"
    CONFIRMED: Final = "confirmed"
    FAILED: Final = "failed"
    UNKNOWN: Final = "unknown"


class ProposalStatus:
    """States of an Expert task proposal, as text: the journal and the app share them."""

    OFFERED: Final = "offered"
    SUBMITTING: Final = "submitting"
    SUBMITTED: Final = "submitted"
    REJECTED: Final = "rejected"
    VOIDED: Final = "voided"
    UNOFFERED: Final = "unoffered"
    INTERRUPTED: Final = "interrupted"


class SubmitPayload(BaseModel):
    """What a submit op sends: the component whose Shikiru takes it, and the request.

    `place` is where the outcome is reported. `retry_of` is the unknown submit that a
    replacement consumed; it is None for a goal the PO sent. `proposal` is the event id of the
    Expert proposal the task belongs to; it is None for a goal. `mode` is the Shikiru task mode;
    None leaves the choice to Shikiru, as a goal does.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    component: str
    request: str
    place: Place
    retry_of: int | None = None
    proposal: int | None = None
    mode: str | None = None
    tool_signal: int | None = None
    tool_label: str | None = None


@dataclass(frozen=True, slots=True)
class SubmitOp:
    """A submit op as the journal keeps it; `task_id` is set once Shikiru has acknowledged it."""

    id: int
    payload: SubmitPayload
    status: str
    task_id: str | None


class SubmitLog(Protocol):
    """Submit ops in the journal. A submit is sent only from an intended op."""

    def intend(self, event_id: int, payload: SubmitPayload, now: datetime) -> SubmitOp:
        """Journal the submit once per inbox event, and return the op as stored."""
        ...

    def intend_tool(
        self, event_id: int, payload: SubmitPayload, now: datetime
    ) -> SubmitOp | None: ...

    def by_event(self, event_id: int) -> SubmitOp | None: ...

    def get(self, op_id: int) -> SubmitOp | None: ...

    def claim(self, op_id: int, now: datetime) -> bool:
        """Move an intended op to issued before the call; exactly one caller wins."""
        ...

    def confirm(self, op_id: int, ack: Ack, now: datetime) -> None:
        """Confirm an issued op with the acknowledgement that carries its task id."""
        ...

    def fail(self, op_id: int, now: datetime) -> None:
        """Fail an issued op that Shikiru rejected."""
        ...

    def uncertain(self, op_id: int, now: datetime) -> None:
        """Mark an issued op unknown: it may have reached Shikiru, so it is never sent again."""
        ...

    def retry(self, prompt_id: int, event_id: int, now: datetime) -> SubmitOp | None:
        """Consume an unknown submit and journal its replacement under the tap's event id.

        The prompt keeps its unknown outcome. A replayed tap gets the replacement it made; None
        when the prompt is not unknown or another tap consumed it first.
        """
        ...

    def unfinished(self) -> list[SubmitOp]:
        """Return the submit ops that are neither confirmed nor failed, oldest first.

        An unknown op that a retry consumed is left out: its replacement carries the question.
        """
        ...


class Reshower(Protocol):
    """Queues a signal again under a stable key, if Shikiru still has it open by default."""

    async def reshow(
        self,
        number: int,
        signal: Signal,
        note: str,
        *,
        key: str,
        even_if_closed: bool = False,
    ) -> bool:
        """Return whether the keyed question or information message was queued."""
        ...


@dataclass(frozen=True, slots=True)
class PendingApproval:
    """An accept or cancel not issued yet, intended or approved; `kind` is what it would issue."""

    op_id: int
    number: int
    project: str
    escalation_id: str
    kind: str


class OpenLog(Protocol):
    """What /pending shows again: the forwarded questions and the approvals awaiting Confirm."""

    def forwarded(self) -> list[tuple[int, Signal]]:
        """Return the forwarded signals with an escalation and their numbers, oldest first."""
        ...

    def pending_approvals(self) -> list[PendingApproval]:
        """Return the accept and cancel ops intended or approved but not issued, oldest first."""
        ...

    def pending_install_approvals(self) -> list[InstallOp]:
        """Return intended install ops, oldest first, for `/pending`."""
        ...


@dataclass(frozen=True, slots=True)
class CompletedEscalation:
    """An escalation signal that reached resolved or closed, with the journal's own times.

    `first_queued_at` is its earliest outbound question or approval, or None if none was recorded.
    """

    created_at: datetime
    final_at: datetime
    first_queued_at: datetime | None


class StatsLog(Protocol):
    """What `stats` reads of the journal.

    Counts are per category, reason, verdict, current op state or recorded install outcome; a None
    category or verdict is an absent one. The states are not outcomes.
    """

    def completed_escalations(self) -> list[CompletedEscalation]: ...
    def handled_without_po(self) -> Mapping[str | None, int]: ...
    def escalation_reasons(self) -> Mapping[str, int]: ...
    def escalation_verdicts(self) -> Mapping[str | None, int]: ...
    def install_states(self) -> Mapping[str, int]: ...
    def install_outcomes(self) -> Mapping[str, int]: ...
