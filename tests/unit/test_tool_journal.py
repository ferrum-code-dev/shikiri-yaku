from datetime import UTC, datetime

from shikiri_yaku.journal.database import Database
from shikiri_yaku.journal.signals import SignalState, SignalStore
from shikiri_yaku.journal.tools import JournalTools
from shikiri_yaku.ports import ToolChoice, ToolItem


def test_full_lists_record_once_and_close_missing_questions() -> None:
    database = Database.open(":memory:")
    journal = JournalTools(database)
    signals = SignalStore(database)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    question = ToolItem("q1", "Question", "Body", (ToolChoice("yes", "Yes"),))
    old_notice = ToolItem("n1", "Old notice", "Body")
    journal.record("example", [question, old_notice], now)
    assert state(signals, "example:tool_question:q1") is SignalState.NEW
    assert state(signals, "example:tool_notice:n1") is SignalState.CLOSED

    new_question = ToolItem("q2", "Changed", "Body", (ToolChoice("yes", "Yes"),))
    new_notice = ToolItem("n2", "New notice", "Body")
    journal.record("example", [new_question, new_notice], now)
    journal.record("example", [new_question, new_notice], now)
    assert state(signals, "example:tool_question:q1") is SignalState.CLOSED
    assert state(signals, "example:tool_question:q2") is SignalState.NEW
    assert state(signals, "example:tool_notice:n2") is SignalState.NEW
    assert len(signals.new()) == 2
    database.close()


def state(signals: SignalStore, signal_id: str) -> SignalState:
    signal = signals.by_id(signal_id)
    assert signal is not None
    return signal.state
