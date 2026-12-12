"""Journal tool commands before delivery and guard their state transitions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from shikiri_yaku.domain.tool_op import ToolCommandOp, ToolCommandPayload
from shikiri_yaku.journal.database import JournalError, stamp
from shikiri_yaku.journal.ops import NewOp, OpState

_KIND = "tool"

if TYPE_CHECKING:
    from datetime import datetime

    from shikiri_yaku.journal.database import Database
    from shikiri_yaku.journal.ops import OpStore, StoredOp


class JournalToolOps:
    """Persist one tool operation per inbound event."""

    def __init__(self, database: Database, ops: OpStore, *, channel_name: str) -> None:
        self._database = database
        self._ops = ops
        self._channel_name = channel_name

    def intend(
        self, event_id: int, project: str, payload: ToolCommandPayload, now: datetime
    ) -> ToolCommandOp:
        row = self._ops.intend(
            NewOp(
                identity=f"{self._channel_name}:tool:{event_id}",
                kind=_KIND,
                project=project,
                payload=payload.model_dump_json(),
            ),
            now,
        )
        op = self._ops.get(row.row_id)
        if op is None:
            message = "tool operation missing"
            raise JournalError(message)
        return _operation(op)

    def claim(self, op: ToolCommandOp, now: datetime) -> bool:
        return self._move(op, OpState.INTENDED, OpState.ISSUED, now)

    def finish(self, op: ToolCommandOp, state: str, response: str, now: datetime) -> bool:
        payload = op.payload.model_copy(update={"response": response})
        return self._move(op, OpState.ISSUED, state, now, payload)

    def issued(self) -> list[ToolCommandOp]:
        return [
            _operation(op)
            for op in self._ops.non_final()
            if op.kind == _KIND and op.state == OpState.ISSUED
        ]

    def _move(
        self,
        op: ToolCommandOp,
        expected: str,
        new: str,
        now: datetime,
        payload: ToolCommandPayload | None = None,
    ) -> bool:
        result = self._database.connection.execute(
            "UPDATE ops SET state = ?, updated_at = ?, payload = COALESCE(?, payload) "
            "WHERE id = ? AND kind = 'tool' AND state = ?",
            (
                new,
                stamp(now),
                None if payload is None else payload.model_dump_json(),
                op.id,
                expected,
            ),
        )
        return result.rowcount == 1


def _operation(op: StoredOp) -> ToolCommandOp:
    if op.payload is None:
        message = "tool operation has no payload"
        raise JournalError(message)
    return ToolCommandOp(
        op.id, op.project, op.state, ToolCommandPayload.model_validate_json(op.payload)
    )
