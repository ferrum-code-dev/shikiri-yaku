"""The composition root and the console entry point: the only module that builds concrete objects.

Only what exists is wired. A port whose adapter is not written yet is not in the composition; its
adapter is added here when it is written. `main` gives the command line this module's composition,
so the command line never imports this module and the concrete objects stay here.
"""

from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from shikiri_yaku import cli
from shikiri_yaku.adapters.agents.registry import AGENTS
from shikiri_yaku.adapters.clock import SystemClock
from shikiri_yaku.adapters.commands import ProcessCommandRunner
from shikiri_yaku.adapters.expert_web import ExpertWeb
from shikiri_yaku.adapters.host_lock import FileHostLock
from shikiri_yaku.adapters.install_files import InstanceInstallFiles
from shikiri_yaku.adapters.shikiru_mcp import ShikiruMcpClient, probe_link, stdio_connector
from shikiri_yaku.adapters.stderr import StderrReporter
from shikiri_yaku.adapters.telegram import (
    MESSAGE_TEXT_LIMIT,
    TELEGRAM_CHANNEL,
    TelegramChannel,
    TelegramChannelCheck,
    TelegramForumTopics,
    TelegramSharedChat,
)
from shikiri_yaku.adapters.telegram_files import DOWNLOAD_LIMIT_BYTES, TelegramFiles
from shikiri_yaku.adapters.telegram_http import HttpBotApi
from shikiri_yaku.adapters.telegram_topics import (
    TelegramPlaces,
    TopicReconciler,
    TopicRepair,
)
from shikiri_yaku.adapters.telegram_updates import TelegramUpdates
from shikiri_yaku.adapters.tools.registry import TOOLS
from shikiri_yaku.app.assessor import Assessor
from shikiri_yaku.app.commands import Commands
from shikiri_yaku.app.copy_editor import CopyEditor
from shikiri_yaku.app.copy_replacer import CopyReplacer
from shikiri_yaku.app.dispatcher import Dispatcher
from shikiri_yaku.app.event_source import EventSource
from shikiri_yaku.app.expert import Ask
from shikiri_yaku.app.expert_admin import AdminAccess, AdminExecutor, recover_admin
from shikiri_yaku.app.expert_ending import ExpertEnding
from shikiri_yaku.app.expert_files import TaskFiles
from shikiri_yaku.app.expert_ladder import LadderExpert
from shikiri_yaku.app.expert_proposals import ExpertProposals
from shikiri_yaku.app.expert_runs import ConversationRuns
from shikiri_yaku.app.expert_sketches import ExpertSketches
from shikiri_yaku.app.expert_turns import ExpertTurns
from shikiri_yaku.app.expert_web import ExpertWebRequests
from shikiri_yaku.app.goal import GoalCommand
from shikiri_yaku.app.health_source import HealthSource
from shikiri_yaku.app.host_facts import HostFacts
from shikiri_yaku.app.inbound_poller import InboundPoller
from shikiri_yaku.app.inbound_service import InboundService
from shikiri_yaku.app.install_executor import InstallExecutor
from shikiri_yaku.app.install_reask import InstallReasker
from shikiri_yaku.app.install_reconciler import InstallReconciler
from shikiri_yaku.app.liveness_source import LivenessSource
from shikiri_yaku.app.loop_guard import LoopGuard
from shikiri_yaku.app.notifier import Notifier
from shikiri_yaku.app.open_command import OpenCommand
from shikiri_yaku.app.outbox_sender import OutboxSender, RoomGone
from shikiri_yaku.app.project_sources import ProjectSources
from shikiri_yaku.app.reasoner_ladder import LadderReasoner
from shikiri_yaku.app.reconciler import ResolveReconciler
from shikiri_yaku.app.replies import Replies
from shikiri_yaku.app.router import Router
from shikiri_yaku.app.scheduler import Expiry, Scheduler
from shikiri_yaku.app.secret_cleanup import SecretCleanup
from shikiri_yaku.app.start_reconciler import StartReconciler
from shikiri_yaku.app.stats import Measures, Stats
from shikiri_yaku.app.status import Status
from shikiri_yaku.app.submit import Submitter
from shikiri_yaku.app.tool_check import ToolCheck
from shikiri_yaku.app.tool_commands import ToolCommands
from shikiri_yaku.app.tools import ToolSync
from shikiri_yaku.domain.rule_classifier import RuleClassifier
from shikiri_yaku.domain.signal import OPERATOR_SCOPE
from shikiri_yaku.extensions.infrastructure.extension import infrastructure_extension
from shikiri_yaku.extensions.infrastructure.install import (
    InstallAction,
    InstallApprovalPresenter,
)
from shikiri_yaku.extensions.infrastructure.install_replies import InstallApprovalReplies
from shikiri_yaku.extensions.infrastructure.preparation import InstallPreparation
from shikiri_yaku.extensions.notice.extension import notice_extension
from shikiri_yaku.extensions.notice.handler import HEALTH_KEY
from shikiri_yaku.extensions.product.extension import product_extension
from shikiri_yaku.extensions.product.forwarder import ProductForwarder
from shikiri_yaku.extensions.review.extension import review_extension
from shikiri_yaku.extensions.tool.extension import QUESTION_KEY as TOOL_QUESTION_KEY
from shikiri_yaku.extensions.tool.extension import ToolHandler, tool_extension
from shikiri_yaku.instance import HOST_LOCK_FILE_NAME
from shikiri_yaku.journal import (
    JOURNAL_FILE_NAME,
    CursorStore,
    Database,
    JournalActions,
    JournalError,
    JournalEvents,
    JournalFinalEdits,
    JournalInbound,
    JournalOutbox,
    JournalReplacements,
    JournalRetries,
    JournalRouting,
    JournalSchedule,
    JournalSources,
    JournalStarts,
    JournalWaits,
    MessageStore,
    OpStore,
    Repairs,
    SignalStore,
)
from shikiri_yaku.journal.conversations import Conversations
from shikiri_yaku.journal.install_reconcile import JournalInstallReconcile
from shikiri_yaku.journal.install_runs import JournalInstallRuns
from shikiri_yaku.journal.open import JournalOpen
from shikiri_yaku.journal.proposals import JournalProposals
from shikiri_yaku.journal.reconcile import JournalReconcile
from shikiri_yaku.journal.replies import JournalReplies
from shikiri_yaku.journal.stats import JournalStats
from shikiri_yaku.journal.submits import JournalSubmits
from shikiri_yaku.journal.tool_ops import JournalToolOps
from shikiri_yaku.journal.tools import JournalTools
from shikiri_yaku.journal.topics import TopicStore
from shikiri_yaku.journal.web import JournalWeb
from shikiri_yaku.ports import Channel, CompositionError, EscalationStatus, ToolContext, ToolError
from shikiri_yaku.settings import (
    ADMIN_APPROVAL_EXPIRY_MIN,
    SHIKIRU_EXECUTABLE,
    CliSettings,
    SettingsError,
    invalid_setting,
    load_settings,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence

    from pydantic import BaseModel

    from shikiri_yaku.adapters.agents.common import AgentAdapter
    from shikiri_yaku.adapters.shikiru_mcp import Connector
    from shikiri_yaku.adapters.telegram import BotApi, FileApi
    from shikiri_yaku.adapters.tools.registry import ToolFactory
    from shikiri_yaku.cli import Job
    from shikiri_yaku.domain.classification import Category, Classifier
    from shikiri_yaku.domain.extension import Extension, Handler
    from shikiri_yaku.domain.signal import Signal
    from shikiri_yaku.ports import (
        AdminCommandRunner,
        ChannelCheck,
        Clock,
        CommandRunner,
        Copies,
        EscalationView,
        ExpertCommandRunner,
        ExpertRung,
        Forwarder,
        Guard,
        InstallLog,
        InstallPreparer,
        InstallProposalLog,
        InstallRunner,
        InstallToolCheck,
        Outbox,
        Places,
        ReasonerRung,
        Reporter,
        Reshower,
        RetryLog,
        ShikiruClient,
        SignalNumbers,
        Sketcher,
        StartLog,
        Tool,
        WaitLog,
    )
    from shikiri_yaku.settings import Component, LadderRung, ReasonerSettings, Settings


REMOVED_NOTE: Final = "closed at startup: the component was removed from the config"
# keep: a copy without buttons that the signal ends, sent before the upgrade, still gets its edit
# keep: a notice with these prefixes still unsent when its signal has closed is never sent
ENDING_NOTICE_PREFIXES: Final = (f"{HEALTH_KEY}:", f"{TOOL_QUESTION_KEY}:")
REASONER_SCRATCH_DIR: Final = "reasoner-scratch"
FALLBACK_SHELL: Final = "/bin/sh"

type LinkFactory = Callable[[str, Path], Connector]
type BotFactory = Callable[[Settings], BotApi]


@dataclass(frozen=True, slots=True)
class Composition:
    settings: Settings
    clock: Clock
    journal: Database
    link_probes: Mapping[str, Callable[[], Awaitable[None]]]
    channel_check: ChannelCheck
    rung_probes: Mapping[str, Callable[[], Awaitable[None]]]
    expert_probes: Mapping[str, Callable[[], Awaitable[None]]]
    tool_probes: Mapping[str, Callable[[], Awaitable[None]]]
    expert: LadderExpert | None
    jobs: Sequence[Job]
    recover: Callable[[], None]

    def close(self) -> None:
        self.journal.close()


@dataclass(frozen=True, slots=True)
class Reasoning:
    """The configured Reasoner: its rungs, the ladder over them and the assessment of a signal."""

    rungs: Sequence[ReasonerRung]
    ladder: LadderReasoner
    assessor: Assessor


def http_bot(settings: Settings) -> BotApi:
    """Return the Bot API transport of the instance's token file and call timeout."""
    return HttpBotApi(settings.telegram.token_file, settings.operator.telegram_call_timeout_s)


def build_channel(settings: Settings, journal: Database, clock: Clock, bot: BotFactory) -> Channel:
    """Build the instance's chat channel from its `[channels.telegram]` section."""
    telegram = settings.telegram
    group_id = telegram.group_id
    bot_api = bot(settings)
    # keep: the factory builds HttpBotApi, which also uploads and downloads; tests may pass less
    files_api = cast("FileApi", bot_api)
    topics = TopicStore(journal)
    forum = None if group_id is None else TelegramForumTopics(bot_api, group_id)
    reconciler = (
        None
        if forum is None
        else TopicReconciler(
            topics,
            forum,
            [component.name for component in settings.components] + list(settings.tools),
            product=settings.product,
        )
    )
    sending = TelegramChannel(files_api, clock)
    return Channel(
        name=TELEGRAM_CHANNEL,
        inbox=TelegramUpdates(bot_api, group_id=group_id),
        sender=sending,
        editor=sending,
        deleter=sending,
        downloads=TelegramFiles(files_api),
        places=TelegramPlaces(
            topics, owners=telegram.owners, group_id=group_id, reconciler=reconciler
        ),
        check=TelegramChannelCheck(
            bot_api,
            telegram.token_file,
            group_id,
            telegram.owners,
            allow_other_members=telegram.allow_other_members,
            shared_group=telegram.shared_group,
            delete_right=settings.expert is not None,
        ),
        owners=frozenset(map(str, telegram.owners)),
        max_text=MESSAGE_TEXT_LIMIT,
        max_file_bytes=DOWNLOAD_LIMIT_BYTES,
        secrets=bot_api.known_secrets if isinstance(bot_api, HttpBotApi) else (),
        rooms=forum,
        shared=TelegramSharedChat(bot_api) if telegram.shared_group else None,
    )


def compose(  # noqa: C901, PLR0915 -- composition wires each job
    settings: Settings,
    directory: Path,
    *,
    link: LinkFactory = stdio_connector,
    bot: BotFactory = http_bot,
    clock: Clock | None = None,
    commands: CommandRunner | None = None,
    tool_registry: Mapping[str, ToolFactory] = TOOLS,
) -> Composition:
    """Build the objects of one instance; the caller closes the result.

    `link` opens a project's MCP link and `bot` makes the Telegram transport; tests give fakes.
    `clock` is the system clock unless a test gives one whose waits are short, and `commands`
    runs the host commands of the Reasoner's CLIs, which are the process runner unless a test
    gives a fake. A ladder that names an adapter no agent registers is a SettingsError, raised
    before the journal is opened.
    """
    _check_adapters(settings)
    validated_tools = _tool_options(settings, tool_registry)
    if settings.admin is not None:
        instance = directory.resolve()
        if any((parent / ".git").exists() for parent in (instance, *instance.parents)) or any(
            instance.is_relative_to(component.path.resolve()) for component in settings.components
        ):
            message = "Admin commands require an instance directory outside repositories"
            raise CompositionError(message)
    try:
        journal = Database.open(directory / JOURNAL_FILE_NAME)
    except JournalError as error:
        raise CompositionError(str(error)) from error
    timeout_s = settings.operator.link_call_timeout_s
    probes = {
        component.name: partial(probe_link, link(SHIKIRU_EXECUTABLE, component.path), timeout_s)
        for component in settings.components
    }
    clock = SystemClock() if clock is None else clock
    commands = ProcessCommandRunner() if commands is None else commands
    reasoning = build_reasoner(settings, directory, journal, clock, commands)
    expert, expert_rungs = build_expert(settings, clock, commands, directory)
    reporter = StderrReporter()
    clients = {
        component.name: shikiru_client(settings, component, clock, link)
        for component in settings.components
    }
    context = ToolContext(
        clock, {name: _OpenEscalations(client) for name, client in clients.items()}
    )
    tools = {
        name: tool_registry[settings.tools[name].adapter].create(options, context)
        for name, options in validated_tools.items()
    }
    tool_sources = {
        name: ToolSync(
            name,
            tool,
            JournalTools(journal),
            HealthSource(
                name,
                JournalSources(CursorStore(journal, SignalStore(journal)), SignalStore(journal)),
                clock,
                settings.operator.link_unreachable_min,
            ),
            clock,
            interval_s=settings.operator.tool_poll_s,
            timeout_s=settings.operator.link_call_timeout_s,
        )
        for name, tool in tools.items()
    }
    starts_reconciler = start_reconciler(settings, journal, clock, clients=clients)
    # keep: the reconciler waits for the links to connect; signals and sources wait for its gate
    jobs = [starts_reconciler.run]
    jobs += [job for source in tool_sources.values() for job in (source.run, source.maintain_link)]
    jobs += [
        job
        for component in settings.components
        for job in project_jobs(
            settings,
            component,
            clients[component.name],
            journal,
            clock,
            settled=starts_reconciler.settled,
        )
    ]
    outbox = JournalOutbox(
        journal, MessageStore(journal, reporter), ending_prefixes=ENDING_NOTICE_PREFIXES
    )
    channel = build_channel(settings, journal, clock, bot)
    places = channel.places
    guard = LoopGuard(
        JournalActions(OpStore(journal)),
        clock,
        retry_budget_per_day=settings.handlers.infrastructure.retry_budget_per_day,
        restart_budget_per_hour=settings.handlers.infrastructure.restart_budget_per_hour,
    )
    notifier = Notifier(outbox, places, clock)
    infrastructure = settings.handlers.infrastructure
    install_shell = os.environ.get("SHELL", FALLBACK_SHELL)
    install_timeout_s = timedelta(minutes=infrastructure.command_timeout_min).total_seconds()
    install_check = ToolCheck(commands, install_shell, install_timeout_s)
    install_proposals = SignalStore(journal)
    install_preparation = InstallPreparation(
        proposals=install_proposals,
        facts=HostFacts(commands, install_shell, install_timeout_s),
        check=install_check,
    )
    extensions = registered_extensions(
        clients,
        guard,
        JournalRetries(journal, OpStore(journal)),
        clock,
        waits=JournalWaits(journal, OpStore(journal)),
        starts=JournalStarts(journal, OpStore(journal), SignalStore(journal)),
        notifier=notifier,
        install_preparation=install_preparation,
        proposals=install_proposals,
        installs=OpStore(journal),
        quota_wait_max=timedelta(hours=infrastructure.quota_wait_max_h),
        quota_wait_margin=timedelta(minutes=infrastructure.quota_wait_margin_min),
        restart_confirm=timedelta(seconds=infrastructure.restart_confirm_s),
        restart_poll=timedelta(seconds=infrastructure.restart_poll_s),
        product=settings.product,
        numbers=SignalStore(journal),
        outbox=outbox,
        places=places,
        notice_tasks_max=settings.handlers.notice.tasks_max,
        max_text=channel.max_text,
    )
    if tool_sources:
        extensions.insert(
            -1,
            tool_extension(
                tool_sources,
                SignalStore(journal),
                outbox,
                clock,
                places,
                max_text=channel.max_text,
                label_max_chars=settings.handlers.product.button_label_max_chars,
            ),
        )
    # keep: copies of an older journal are marked before any signal is routed or any copy is sent
    Repairs(journal).adopt_legacy_standing(
        [copy for extension in extensions for copy in extension.legacy_copies]
    )
    # keep: renamed keys are rewritten before any tap or reply looks one up
    Repairs(journal).rename_keys()
    forwarder = ProductForwarder(
        settings.handlers.product.message_title_max_chars,
        clients,
        outbox,
        clock,
        places,
        button_label_max_chars=settings.handlers.product.button_label_max_chars,
        max_text=channel.max_text,
    )
    host_lock = FileHostLock(
        directory.parent / HOST_LOCK_FILE_NAME, clock, infrastructure.host_lock_poll_s
    )
    install_executor = InstallExecutor(
        JournalInstallRuns(journal, SignalStore(journal), OpStore(journal)),
        clients,
        forwarder,
        install_check,
        commands,
        host=host_lock,
        files=InstanceInstallFiles(directory),
        clock=clock,
        shell=install_shell,
        timeout_s=install_timeout_s,
        tail_lines=infrastructure.install_output_tail_lines,
        forward_retry_s=settings.operator.forward_retry_s,
    )
    conversations = Conversations(journal)
    admins = frozenset(map(str, () if settings.admin is None else settings.admin.admins))
    access = AdminAccess(conversations, clock, admins=admins)
    rooms = channel.rooms
    runs = ConversationRuns()
    ending: ExpertEnding | None = None
    proposals: ExpertProposals | None = None
    turns = None
    if expert is not None and settings.expert is not None and rooms is not None:
        ending = ExpertEnding(
            conversations,
            runs,
            rooms,
            outbox,
            clock,
            places=places,
            directory=directory,
            retention=timedelta(days=settings.expert.retention_days),
            admin_idle=timedelta(minutes=settings.admin_idle_min),
            final=JournalFinalEdits(
                journal, _journal_replies(journal, channel.name), max_text=channel.max_text
            ),
        )
        admin_executor = None
        if settings.admin is not None:
            admin_executor = AdminExecutor(
                JournalProposals(journal, OpStore(journal), channel_name=channel.name),
                conversations,
                cast("AdminCommandRunner", commands),
                host_lock,
                outbox,
                clock,
                directory=directory,
                shell=install_shell,
                timeout_s=settings.admin.command_timeout_s,
                max_bytes=settings.admin.output_max_bytes,
                secrets=channel.secrets,
                rooms=rooms,
                max_text=channel.max_text,
            )
        proposals = ExpertProposals(
            JournalProposals(journal, OpStore(journal), channel_name=channel.name),
            conversations,
            Submitter(
                JournalSubmits(journal, OpStore(journal), channel_name=channel.name),
                clients,
                clock,
            ),
            JournalFinalEdits(
                journal, _journal_replies(journal, channel.name), max_text=channel.max_text
            ),
            outbox,
            clock,
            max_text=channel.max_text,
            rooms=rooms,
            access=access,
            approval_expiry_min=(
                settings.admin.approval_expiry_min
                if settings.admin is not None
                else ADMIN_APPROVAL_EXPIRY_MIN
            ),
            files=TaskFiles(directory),
        )
        ending.admin_expiry = proposals.expire_admin
        sketches = ExpertSketches(
            build_sketcher(settings, commands),
            outbox,
            clock,
            directory=directory,
            rooms=rooms,
            known_secrets=channel.secrets,
            outbox_interval_s=settings.operator.outbox_interval_s,
        )
        turns = ExpertTurns(
            conversations,
            outbox,
            clock,
            expert=expert,
            rooms=rooms,
            clients=clients,
            scope={component.name: component.path for component in settings.components},
            directory=directory,
            max_text=channel.max_text,
            max_file_bytes=channel.max_file_bytes,
            runs=runs,
            ending=ending,
            proposals=proposals,
            downloads=channel.downloads,
            sketches=sketches,
            admins=admins,
            known_secrets=channel.secrets,
            admin_executor=admin_executor,
            web=ExpertWebRequests(
                JournalWeb(journal),
                outbox,
                clock,
                rooms=rooms,
                access=access,
            ),
        )
    ask = Ask(
        conversations,
        outbox,
        clock,
        configured=expert is not None,
        rooms=rooms,
        shared=channel.shared,
        turns=turns,
        scope={component.name: component.path for component in settings.components},
        max_text=channel.max_text,
        final=JournalFinalEdits(
            journal, _journal_replies(journal, channel.name), max_text=channel.max_text
        ),
        admins=admins,
    )
    assess = None if reasoning is None else reasoning.assessor.assess
    jobs += routing_jobs(
        settings,
        journal,
        clock,
        classifier=RuleClassifier(extensions, assess),
        handlers={extension.category: extension.handler for extension in extensions},
        fallback=forwarder,
        reporter=reporter,
        settled=starts_reconciler.settled,
        standing_on_failure=failure_policy(extensions),
        expiry=ending,
    )
    jobs.append(outbox_job(settings, outbox, clock, channel, gone=ending))
    tool_commands = ToolCommands(
        tool_sources,
        JournalToolOps(journal, OpStore(journal), channel_name=channel.name),
        outbox,
        clock,
        max_text=channel.max_text,
    )
    goal = goal_command(
        journal,
        clients,
        outbox,
        clock,
        places,
        channel=channel.name,
        max_text=channel.max_text,
        shared_chat=channel.shared is not None,
        tool_names=settings.tools.keys(),
    )
    inbound = inbound_job(
        settings,
        journal,
        outbox,
        clock,
        clients=clients,
        reshower=forwarder,
        forwarder=forwarder,
        channel=channel,
        goal=goal,
        places=places,
        install_runner=install_executor,
        ask=ask,
        turns=turns,
        proposals=proposals,
        tools=tool_sources,
        tool_commands=tool_commands if tool_sources else None,
    )

    async def inbound_after_admin_recovery() -> None:
        if turns is not None:
            await turns.resume_admin_followups()
        await inbound()

    jobs.append(inbound_after_admin_recovery)
    jobs.append(secret_cleanup_job(settings, journal, channel, clock))
    jobs += copy_jobs(settings, journal, reporter, channel, clock, copies=outbox)
    jobs.append(reconcile_job(settings, journal, clock, clients=clients, reshower=forwarder))
    jobs.append(
        after_settled(
            starts_reconciler.settled,
            install_reconcile_job(
                settings,
                journal,
                clock,
                clients=clients,
                reshower=forwarder,
                runner=install_executor,
                check=install_check,
                outbox=outbox,
                places=places,
            ),
        )
    )

    def recover() -> None:
        # keep: operator health signals belong to no component; a restart must not close them
        SignalStore(journal).close_removed(
            (*clients, *tools, OPERATOR_SCOPE), REMOVED_NOTE, clock.now()
        )
        goal.recover()
        tool_commands.recover()
        recover_admin(
            JournalProposals(journal, OpStore(journal), channel_name=channel.name),
            conversations,
            clock,
            outbox,
            rooms=rooms,
        )
        if turns is not None:
            turns.recover()
        asyncio.run(places.prepare())

    rung_probes = {} if reasoning is None else {rung.name: rung.probe for rung in reasoning.rungs}
    return Composition(
        settings=settings,
        clock=clock,
        journal=journal,
        link_probes=probes,
        channel_check=channel.check,
        rung_probes=rung_probes,
        expert_probes={rung.name: rung.probe for rung in expert_rungs},
        tool_probes={name: partial(_probe_tool, tool, timeout_s) for name, tool in tools.items()},
        expert=expert,
        jobs=jobs,
        recover=recover,
    )


class _OpenEscalations:
    def __init__(self, client: ShikiruClient) -> None:
        self._client = client

    async def list_escalations(self) -> list[EscalationView]:
        return [
            view
            for view in await self._client.list_escalations()
            if view.escalation.status == EscalationStatus.OPEN
        ]


def _tool_options(settings: Settings, registry: Mapping[str, ToolFactory]) -> dict[str, BaseModel]:
    result: dict[str, BaseModel] = {}
    for name, tool in settings.tools.items():
        factory = registry.get(tool.adapter)
        if factory is None:
            key = f"tools.{name}.adapter"
            raise invalid_setting(key, f"unknown adapter '{tool.adapter}'")
        try:
            result[name] = factory.options.model_validate(tool.options, extra="forbid")
        except ValidationError as error:
            key = f"tools.{name}.options"
            raise invalid_setting(key, str(error)) from error
    return result


async def _probe_tool(tool: Tool, timeout_s: float) -> None:
    try:
        async with asyncio.timeout(timeout_s):
            await tool.probe()
    except Exception as error:
        raise ToolError(str(error)) from error


def _check_adapters(settings: Settings) -> None:
    # keep: settings cannot read the registry, so the check runs here, before any file is opened
    if settings.reasoner is not None:
        _check_ladder("reasoner", settings.reasoner.ladder, lambda agent: agent.reasoner)
    if settings.expert is not None:
        _check_ladder("expert", settings.expert.ladder, lambda agent: agent.expert)


def _check_ladder(
    section: str, ladder: Sequence[LadderRung], factory: Callable[[AgentAdapter], object]
) -> None:
    for index, rung in enumerate(ladder):
        key = f"{section}.ladder[{index}].adapter"
        if rung.adapter not in AGENTS:
            names = ", ".join(sorted(AGENTS))
            raise invalid_setting(
                key, f"unknown adapter '{rung.adapter}'; the adapters are {names}"
            )
        if factory(AGENTS[rung.adapter]) is None:
            offered = sorted(name for name, agent in AGENTS.items() if factory(agent) is not None)
            names = ", ".join(offered)
            problem = (
                f"adapter '{rung.adapter}' has no {section} rung; the adapters with one are {names}"
            )
            raise invalid_setting(key, problem)


def _expert_factory(adapter: str) -> Callable[..., ExpertRung]:
    factory = AGENTS[adapter].expert
    if factory is None:  # keep: _check_adapters refuses such a ladder before this runs
        key = "expert.ladder"
        problem = f"adapter '{adapter}' has no expert rung"
        raise invalid_setting(key, problem)
    return factory


def build_expert(
    settings: Settings, clock: Clock, commands: CommandRunner, directory: Path
) -> tuple[LadderExpert | None, list[ExpertRung]]:
    """Build the optional Expert and its probes."""
    expert_rungs = (
        []
        if settings.expert is None
        else [
            _expert_factory(rung.adapter)(
                rung.model,
                cast("ExpertCommandRunner", commands),
                effort=rung.effort,
                timeout_s=settings.expert.timeout_s,
                journal_path=directory / JOURNAL_FILE_NAME,
                web_timeout_s=settings.expert.web_timeout_s,
                web_max_bytes=settings.expert.web_max_bytes,
                web_max_redirects=settings.expert.web_max_redirects,
            )
            for rung in settings.expert.ladder
        ]
    )
    expert = (
        None
        if settings.expert is None
        else LadderExpert(
            expert_rungs,
            clock,
            cooldown=timedelta(minutes=settings.expert.cooldown_min),
            max_parallel=settings.expert.max_parallel,
            handoff_turns=settings.expert.handoff_turns,
            timeout_s=settings.expert.timeout_s,
        )
    )
    return expert, expert_rungs


def build_sketcher(settings: Settings, commands: CommandRunner) -> Sketcher | None:
    """Return the sketcher of the first Expert rung whose agent can draw, or None without one."""
    if settings.expert is None:
        return None
    for rung in settings.expert.ladder:
        factory = AGENTS[rung.adapter].sketcher
        if factory is not None:
            return factory(
                rung.model,
                cast("ExpertCommandRunner", commands),
                effort=rung.effort,
                timeout_s=settings.expert.sketch_timeout_s,
            )
    return None


def build_reasoner(
    settings: Settings,
    directory: Path,
    journal: Database,
    clock: Clock,
    commands: CommandRunner,
) -> Reasoning | None:
    """Return the configured Reasoner, or None when the config has no `[reasoner]` section."""
    config = settings.reasoner
    if config is None:
        return None
    rungs = reasoner_rungs(config, commands, directory / REASONER_SCRATCH_DIR)
    ladder = LadderReasoner(
        rungs,
        clock,
        cooldown=timedelta(minutes=config.cooldown_min),
        max_parallel=config.max_parallel,
    )
    signals = SignalStore(journal)
    sources = JournalSources(CursorStore(journal, signals), signals)
    health = HealthSource(OPERATOR_SCOPE, sources, clock, settings.operator.link_unreachable_min)
    facts = HostFacts(commands, os.environ.get("SHELL", FALLBACK_SHELL), config.timeout_s)
    assessor = Assessor(ladder, facts, health, deadline_s=config.timeout_s)
    return Reasoning(rungs, ladder, assessor)


def reasoner_rungs(
    config: ReasonerSettings, commands: CommandRunner, scratch_root: Path
) -> list[ReasonerRung]:
    """Return one rung per ladder entry, each built by the class of its adapter.

    The rungs run one after another, so each gets an equal share of `reasoner.timeout_s`. A rung
    that hangs cannot use the time reserved for the next rung.
    """
    share_s = config.timeout_s / len(config.ladder)
    return [
        AGENTS[rung.adapter].reasoner(
            rung.model,
            commands,
            effort=rung.effort,
            timeout_s=share_s,
            input_max_chars=config.input_max_chars,
            scratch_root=scratch_root,
        )
        for rung in config.ladder
    ]


def registered_extensions(
    clients: Mapping[str, ShikiruClient],
    guard: Guard,
    retries: RetryLog,
    clock: Clock,
    *,
    waits: WaitLog,
    starts: StartLog,
    notifier: Notifier,
    install_preparation: InstallPreparer,
    proposals: InstallProposalLog,
    installs: InstallLog,
    quota_wait_max: timedelta,
    quota_wait_margin: timedelta,
    restart_confirm: timedelta,
    restart_poll: timedelta,
    product: str,
    numbers: SignalNumbers,
    outbox: Outbox,
    places: Places,
    notice_tasks_max: int,
    max_text: int,
) -> list[Extension]:
    """Return the extensions of this build, in classification order; the catch-all comes last."""
    install = InstallAction(
        preparation=install_preparation,
        proposals=proposals,
        numbers=numbers,
        installs=installs,
        outbox=outbox,
        clock=clock,
        places=places,
    )
    infrastructure = infrastructure_extension(
        clients,
        guard,
        retries,
        clock,
        waits=waits,
        starts=starts,
        notifier=notifier,
        install=install,
        quota_wait_max=quota_wait_max,
        quota_wait_margin=quota_wait_margin,
        restart_confirm=restart_confirm,
        restart_poll=restart_poll,
    )
    review = review_extension(
        clients,
        numbers,
        outbox,
        clock,
        product=product,
        places=places,
        max_text=max_text,
    )
    notice = notice_extension(
        clients,
        numbers,
        outbox,
        notifier,
        clock,
        places=places,
        tasks_max=notice_tasks_max,
        max_text=max_text,
    )
    return [infrastructure, review, notice, product_extension()]


def shikiru_client(
    settings: Settings, component: Component, clock: Clock, link: LinkFactory
) -> ShikiruMcpClient:
    """Return the project's one client, which its supervisor, sources and forwarder share."""
    operator = settings.operator
    return ShikiruMcpClient(
        link(SHIKIRU_EXECUTABLE, component.path),
        clock,
        backoff_initial_s=operator.link_backoff_initial_s,
        backoff_max_s=operator.link_backoff_max_s,
        call_timeout_s=operator.link_call_timeout_s,
        runner=ProcessCommandRunner(),
        start_argv=[SHIKIRU_EXECUTABLE, "--project", str(component.path), "start"],
        start_timeout_s=operator.link_start_timeout_s,
        doctor_argv=[SHIKIRU_EXECUTABLE, "--project", str(component.path), "--json", "doctor"],
    )


def project_jobs(
    settings: Settings,
    component: Component,
    client: ShikiruMcpClient,
    journal: Database,
    clock: Clock,
    *,
    settled: asyncio.Event,
) -> list[Job]:
    """Return the link supervisor and the sources of one project, which wait for `settled`."""
    operator = settings.operator
    signals = SignalStore(journal)
    cursors = CursorStore(journal, signals)
    sources = JournalSources(cursors, signals)
    health = HealthSource(component.name, sources, clock, operator.link_unreachable_min)
    events = EventSource(
        component.name,
        client,
        JournalEvents(journal, cursors, OpStore(journal)),
        clock,
        operator.event_wait_s,
    )
    liveness = LivenessSource(
        component.name,
        client,
        sources,
        clock,
        stop_grace_min=operator.stop_grace_min,
        events=events,
    )
    project_sources = ProjectSources(
        events,
        liveness,
        health,
        clock,
        event_wait_s=operator.event_wait_s,
        interval_s=operator.liveness_interval_s,
    )
    return [client.supervise, after_settled(settled, project_sources.run)]


def failure_policy(extensions: Sequence[Extension]) -> Callable[[Signal], bool]:
    """Return the Router's policy: a failure stands when an extension's predicate says so."""
    predicates = [extension.stands_on_failure for extension in extensions]

    def stands(signal: Signal) -> bool:
        return any(predicate(signal) for predicate in predicates)

    return stands


def routing_jobs(
    settings: Settings,
    journal: Database,
    clock: Clock,
    *,
    classifier: Classifier,
    handlers: Mapping[Category, Handler],
    fallback: Forwarder,
    reporter: Reporter,
    settled: asyncio.Event,
    standing_on_failure: Callable[[Signal], bool],
    expiry: Expiry | None = None,
) -> list[Job]:
    """Return the Dispatcher and the Scheduler, which share one Router and wait for `settled`."""
    operator = settings.operator
    signals = SignalStore(journal)
    routing = JournalRouting(journal, signals)
    router = Router(
        classifier,
        handlers,
        fallback,
        routing,
        clock,
        handler_timeout_s=operator.handler_timeout_s,
        forward_retry_s=operator.forward_retry_s,
        standing_on_failure=standing_on_failure,
    )
    dispatcher = Dispatcher(routing, router, clock, interval_s=operator.dispatch_interval_s)
    scheduler = Scheduler(
        schedule_log(journal, reporter),
        router,
        clock,
        interval_s=operator.scheduler_interval_s,
        reminder_first_h=settings.handlers.product.reminder_first_h,
        reminder_repeat_h=settings.handlers.product.reminder_repeat_h,
        expiry=expiry,
    )
    return [after_settled(settled, dispatcher.run), after_settled(settled, scheduler.run)]


def after_settled(settled: asyncio.Event, job: Job) -> Job:
    """Return the job, which starts only once `settled` is set."""

    async def run() -> None:
        await settled.wait()
        await job()

    return run


def outbox_job(
    settings: Settings,
    outbox: Outbox,
    clock: Clock,
    channel: Channel,
    *,
    gone: RoomGone | None = None,
) -> Job:
    """Return the one sender of the outbox; it delivers questions, notices and reminders alike."""
    sender = OutboxSender(
        outbox, channel.sender, clock, interval_s=settings.operator.outbox_interval_s, gone=gone
    )
    return sender.run


def inbound_job(
    settings: Settings,
    journal: Database,
    outbox: Outbox,
    clock: Clock,
    *,
    clients: Mapping[str, ShikiruClient],
    reshower: Reshower,
    forwarder: Forwarder,
    channel: Channel,
    goal: GoalCommand,
    places: Places,
    install_runner: InstallRunner,
    ask: Ask | None = None,
    turns: ExpertTurns | None = None,
    proposals: ExpertProposals | None = None,
    tools: Mapping[str, ToolSync] | None = None,
    tool_commands: ToolCommands | None = None,
) -> Job:
    """Return the one poller of the PO's chat; it applies taps and replies as they arrive."""
    operator = settings.operator
    signals = SignalStore(journal)
    log = JournalInbound(journal)
    poller = InboundPoller(
        channel.inbox,
        log,
        clock,
        channel=channel.name,
        owners=channel.owners,
        wait_s=operator.telegram_poll_wait_s,
    )
    sources = JournalSources(CursorStore(journal, signals), signals)
    open_log = JournalOpen(journal, signals)
    tool_reshower = ToolHandler(
        {} if tools is None else tools,
        signals,
        outbox,
        clock,
        places,
        max_text=channel.max_text,
        label_max_chars=settings.handlers.product.button_label_max_chars,
    )
    opened = OpenCommand(
        open_log,
        clients,
        reshower,
        outbox,
        clock,
        places=places,
        max_text=channel.max_text,
        install_approval=InstallApprovalPresenter(),
        approval_expiry_h=settings.handlers.infrastructure.approval_expiry_h,
        tools=tools,
        tool_questions=open_log,
        tool_reshower=tool_reshower,
    )
    commands = Commands(
        outbox,
        clock,
        Status(
            clients,
            sources,
            clock,
            open_log,
            approval_expiry_h=settings.handlers.infrastructure.approval_expiry_h,
            tools=tools,
            tool_questions=open_log,
        ),
        opened,
        goal,
        places=places,
        max_text=channel.max_text,
        name_max_chars=operator.command_name_max_chars,
        shared=channel.shared,
        ask=ask,
        tool_names=() if tools is None else tools.keys(),
        tool_commands=tool_commands,
    )
    replies = Replies(
        JournalReplies(journal, signals, OpStore(journal), channel_name=channel.name),
        outbox,
        clock,
        clients,
        channel=channel.name,
        max_text=channel.max_text,
        commands=commands,
        goal=goal,
        install_replies=InstallApprovalReplies(
            OpStore(journal),
            clients,
            forwarder,
            outbox,
            clock,
            approval_expiry_h=settings.handlers.infrastructure.approval_expiry_h,
            runner=install_runner,
        ),
        proposals=proposals,
        expert_turns=turns,
        tools=tools,
        tool_actions=tool_commands,
    )
    health = HealthSource(OPERATOR_SCOPE, sources, clock, operator.link_unreachable_min)
    service = InboundService(
        poller,
        log,
        replies,
        health,
        clock,
        interval_s=operator.inbound_interval_s,
        # keep: an open health signal keeps this scope, so the upgrade must not change its value
        health_scope=f"{channel.name}_inbound_batch",
        expert=turns,
    )
    return service.run


def _journal_replies(journal: Database, channel_name: str) -> JournalReplies:
    return JournalReplies(
        journal, SignalStore(journal), OpStore(journal), channel_name=channel_name
    )


def goal_command(
    journal: Database,
    clients: Mapping[str, ShikiruClient],
    outbox: Outbox,
    clock: Clock,
    places: Places,
    *,
    channel: str,
    max_text: int,
    shared_chat: bool = False,
    tool_names: Collection[str] = (),
) -> GoalCommand:
    """Return the /submit command, which journals its submits and replies."""
    submitter = Submitter(
        JournalSubmits(journal, OpStore(journal), channel_name=channel), clients, clock
    )
    replies = JournalReplies(journal, SignalStore(journal), OpStore(journal), channel_name=channel)
    return GoalCommand(
        submitter,
        replies,
        clients,
        outbox,
        clock,
        places=places,
        max_text=max_text,
        shared_chat=shared_chat,
        tool_names=tool_names,
    )


def secret_cleanup_job(
    settings: Settings, journal: Database, channel: Channel, clock: Clock
) -> Job:
    """Return the job that deletes the PO's messages which carried a secret."""
    cleanup = SecretCleanup(
        JournalInbound(journal),
        channel.deleter,
        clock,
        interval_s=settings.operator.inbound_interval_s,
    )
    return cleanup.run


def copy_edit_job(
    settings: Settings, journal: Database, copies: Copies, channel: Channel, clock: Clock
) -> Job:
    """Return the job that removes the buttons from every copy of a resolved question."""
    signals = SignalStore(journal)
    replies = JournalReplies(journal, signals, OpStore(journal), channel_name=channel.name)
    editor = CopyEditor(
        JournalFinalEdits(
            journal,
            replies,
            max_text=channel.max_text,
            ending_prefixes=ENDING_NOTICE_PREFIXES,
        ),
        copies,
        channel.editor,
        channel.deleter,
        clock,
        interval_s=settings.operator.inbound_interval_s,
    )
    return editor.run


def copy_jobs(
    settings: Settings,
    journal: Database,
    reporter: Reporter,
    channel: Channel,
    clock: Clock,
    *,
    copies: Copies,
) -> list[Job]:
    """Return the jobs that finish the copies of resolved questions and delete the replaced ones."""
    messages = MessageStore(journal, reporter)
    return [
        copy_edit_job(settings, journal, copies, channel, clock),
        replacement_job(settings, journal, messages, channel, clock),
    ]


def replacement_job(
    settings: Settings, journal: Database, messages: MessageStore, channel: Channel, clock: Clock
) -> Job:
    """Return the job that deletes the copies a newer copy of the same slot has replaced."""
    replacer = CopyReplacer(
        JournalReplacements(journal, messages, max_text=channel.max_text),
        channel.deleter,
        clock,
        interval_s=settings.operator.inbound_interval_s,
    )
    return replacer.run


def reconcile_job(
    settings: Settings,
    journal: Database,
    clock: Clock,
    *,
    clients: Mapping[str, ShikiruClient],
    reshower: Reshower,
) -> Job:
    """Return the reconciler of issued resolves; it settles what a restart left uncertain."""
    operator = settings.operator
    signals = SignalStore(journal)
    reconciler = ResolveReconciler(
        JournalReconcile(journal, signals, OpStore(journal)),
        JournalSources(CursorStore(journal, signals), signals),
        reshower,
        clients,
        clock,
        lost_command_min=operator.lost_command_min,
        interval_s=operator.liveness_interval_s,
    )
    return reconciler.run


def install_reconcile_job(
    settings: Settings,
    journal: Database,
    clock: Clock,
    *,
    clients: Mapping[str, ShikiruClient],
    reshower: Reshower,
    runner: InstallRunner,
    check: InstallToolCheck,
    outbox: Outbox,
    places: Places,
) -> Job:
    """Return the recurring install recovery job."""
    signals = SignalStore(journal)
    reasker = InstallReasker(OpStore(journal), InstallApprovalPresenter(), outbox, places, clock)
    reconciler = InstallReconciler(
        JournalInstallReconcile(journal, signals, OpStore(journal)),
        JournalSources(CursorStore(journal, signals), signals),
        clients,
        runner,
        reshower=reshower,
        check=check,
        reasker=reasker,
        clock=clock,
        lost_command_min=settings.operator.lost_command_min,
        interval_s=settings.operator.liveness_interval_s,
    )
    return reconciler.run


def start_reconciler(
    settings: Settings,
    journal: Database,
    clock: Clock,
    *,
    clients: Mapping[str, ShikiruClient],
) -> StartReconciler:
    """Return the reconciler of engine starts a restart left unsettled; it never starts again.

    Its `settled` event gates the signals and sources, so they never act on an unsettled start.
    """
    infrastructure = settings.handlers.infrastructure
    signals = SignalStore(journal)
    return StartReconciler(
        JournalStarts(journal, OpStore(journal), signals),
        clients,
        clock,
        confirm_within=timedelta(seconds=infrastructure.restart_confirm_s),
        interval_s=infrastructure.restart_poll_s,
    )


EXPERT_WEB_COMMAND: Final = "_expert-web"


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command with this module's composition; the console entry point calls this."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == EXPERT_WEB_COMMAND:
        return _serve_expert_web(args[1:])
    settings = CliSettings()
    return cli.main(
        args,
        compose,
        stats_measures,
        adopt_topic,
        forget_topic,
        commands=ProcessCommandRunner(),
        clock=SystemClock(),
        cli_settings=settings,
    )


def stats_measures(directory: Path) -> Measures:
    """Return the figures of one instance's journal, which must exist; nothing else is composed."""
    journal = _existing_journal(directory)
    try:
        return Stats(JournalStats(journal)).measure()
    finally:
        journal.close()


def adopt_topic(directory: Path, component: str, thread_id: int) -> str:
    """Mark the topic of a component open with a thread of the forum.

    The component must be named in config.toml: start-up reads only those components' topics.
    """
    names = _component_names(directory)
    # keep: the config was read, so the directory is an instance, and a journal may start here
    journal = _open_journal(directory)
    return _change_topics(journal, names, lambda repair: repair.adopt(component, thread_id))


def forget_topic(directory: Path, component: str) -> str:
    """Delete the creating topic of a component, so that start-up creates one."""
    # keep: forget needs no config, so a damaged config.toml does not stop it
    journal = _existing_journal(directory)
    return _change_topics(journal, (), lambda repair: repair.forget(component))


def _component_names(directory: Path) -> list[str]:
    try:
        settings = load_settings(directory)
    except SettingsError as error:
        raise CompositionError(str(error)) from error
    return [component.name for component in settings.components] + list(settings.tools)


def _change_topics(
    journal: Database, components: Sequence[str], change: Callable[[TopicRepair], str]
) -> str:
    try:
        return change(TopicRepair(TopicStore(journal), components))
    finally:
        journal.close()


def _existing_journal(directory: Path) -> Database:
    # keep: Database.open creates a missing file, which would make a journal out of a typo
    path = directory / JOURNAL_FILE_NAME
    if not path.exists():
        message = f"no journal at {path}"
        raise CompositionError(message)
    return _open_journal(directory)


def _open_journal(directory: Path) -> Database:
    try:
        return Database.open(directory / JOURNAL_FILE_NAME)
    except JournalError as error:
        raise CompositionError(str(error)) from error


def schedule_log(journal: Database, reporter: Reporter) -> JournalSchedule:
    """Build the reminder schedule, which reminds standing messages until the PO stops them."""
    return JournalSchedule(
        journal,
        SignalStore(journal),
        MessageStore(journal, reporter),
        OpStore(journal),
    )


def _serve_expert_web(args: list[str]) -> int:
    path, update_id, timeout, maximum, redirects = args
    journal = _existing_journal(Path(path).parent)
    web = ExpertWeb(
        JournalWeb(journal),
        int(update_id),
        timeout_s=float(timeout),
        max_bytes=int(maximum),
        max_redirects=int(redirects),
    )
    server = FastMCP("expert_web")
    server.tool(name="web_fetch")(web.fetch)
    try:
        server.run()
    finally:
        journal.close()
    return 0
