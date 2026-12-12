"""Atomic recording of a tool's complete item list."""

from __future__ import annotations

from typing import TYPE_CHECKING

from shikiri_yaku.domain.signal import Kind
from shikiri_yaku.journal.database import stamp
from shikiri_yaku.journal.signals import NewSignal, SignalState, SignalStore

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from shikiri_yaku.journal.database import Database
    from shikiri_yaku.ports import ToolItem


class JournalTools:
    """Record each full list and close questions absent from it in one transaction."""

    def __init__(self, database: Database) -> None:
        self._database = database
        self._signals = SignalStore(database)

    def record(self, name: str, items: Sequence[ToolItem], now: datetime) -> None:
        with self._database.transaction() as connection:
            cursor = f"tool:{name}"
            first = (
                connection.execute("SELECT 1 FROM cursors WHERE project = ?", (cursor,)).fetchone()
                is None
            )
            ids: set[str] = set()
            for item in items:
                kind = Kind.TOOL_QUESTION if item.choices else Kind.TOOL_NOTICE
                signal_id = f"{name}:{kind}:{item.id}"
                ids.add(signal_id)
                inserted = self._signals.insert_if_absent(
                    NewSignal(signal_id, name, kind, "", f"{item.title}\n\n{item.body}"), now
                )
                if first and kind is Kind.TOOL_NOTICE and inserted.is_new:
                    self._signals.transition(
                        inserted.row_id, SignalState.NEW, SignalState.CLOSED, now
                    )
            rows = connection.execute(
                "SELECT id FROM signals WHERE project = ? AND kind = ? AND state NOT IN (?, ?)",
                (name, Kind.TOOL_QUESTION, SignalState.CLOSED, SignalState.RESOLVED),
            ).fetchall()
            for row in rows:
                if row["id"] not in ids:
                    connection.execute(
                        "UPDATE signals SET state = ?, updated_at = ?, final_line = "
                        "COALESCE(final_line, ?) WHERE id = ?",
                        (SignalState.CLOSED, stamp(now), f"Closed in {name}", row["id"]),
                    )
            connection.execute(
                "INSERT INTO cursors (project, last_event_id) VALUES (?, 0) "
                "ON CONFLICT (project) DO NOTHING",
                (cursor,),
            )
