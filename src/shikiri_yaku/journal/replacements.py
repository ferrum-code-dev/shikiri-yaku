"""The copies a newer copy of their slot replaced, and the journal of their deletion.

A copy is superseded when a newer copy of the same slot, signal and place has been sent. Its
deletion is journaled before the platform is asked. A copy the platform will not delete keeps its
text and is edited to the line that says it was replaced; a transient failure puts it back.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from shikiri_yaku.domain.outbound import REMINDERS_STOPPED_LINE, TASK_SLOT_PREFIX
from shikiri_yaku.journal.final_edits import final_copy
from shikiri_yaku.journal.messages import Delivery, Direction
from shikiri_yaku.ports import Message, SentCopy

if TYPE_CHECKING:
    from shikiri_yaku.journal.database import Database
    from shikiri_yaku.journal.messages import MessageStore

_BODY = TypeAdapter(Message)


class JournalReplacements:
    """The journal side of the Replacements port: supersession is computed here, in SQL.

    Only copies that show as live are superseded: a sent copy with a slot and a body, and either no
    final state or the reminders-stopped line, which a tap leaves on a copy still shown. A copy with
    any other final state is finished by the CopyEditor instead.

    A slot of a task (`TASK_SLOT_PREFIX`) is replaced by a newer copy of it from any signal, because
    a task's newer pull request is a new signal; every other slot needs the same signal.
    """

    def __init__(self, database: Database, messages: MessageStore, *, max_text: int) -> None:
        self._database = database
        self._messages = messages
        self._max_text = max_text

    def superseded(self) -> list[SentCopy]:
        rows = self._database.connection.execute(
            """
            SELECT old.id, old.platform_message_id FROM messages AS old
            WHERE old.direction = :out AND old.delivery = :sent AND old.slot IS NOT NULL
              AND old.body IS NOT NULL
              AND (old.final_body IS NULL OR old.final_line = :stopped)
              AND EXISTS (
                SELECT 1 FROM messages AS newer
                WHERE newer.id > old.id AND newer.direction = :out AND newer.delivery = :sent
                  AND newer.slot = old.slot
                  AND (newer.signal_number IS old.signal_number OR old.slot GLOB :task_slots)
                  AND newer.channel = old.channel AND newer.place = old.place
              )
            ORDER BY old.id
            """,
            {
                "out": Direction.OUT,
                "sent": Delivery.SENT,
                "stopped": REMINDERS_STOPPED_LINE,
                "task_slots": f"{TASK_SLOT_PREFIX}*",
            },
        ).fetchall()
        return [SentCopy(row["id"], row["platform_message_id"]) for row in rows]

    def begin_deletion(self, message_id: int) -> None:
        self._database.connection.execute(
            "UPDATE messages SET delivery = ? WHERE id = ? AND direction = ? AND delivery = ?",
            (Delivery.DELETE_ATTEMPTED, message_id, Direction.OUT, Delivery.SENT),
        )

    def keep_replaced(self, message_id: int, line: str, reason: str) -> None:
        """Keep the copy as its final state, with the line and no buttons, and no slot to replace.

        The slot is cleared so the copy is never offered for deletion again, and the reason of the
        refusal stays on it. No PO notice is queued: nothing the PO sent or saw was refused.
        """
        connection = self._database.connection
        with self._database.transaction():
            row = connection.execute(
                "SELECT id, body FROM messages WHERE id = ? AND direction = ? AND delivery = ?",
                (message_id, Direction.OUT, Delivery.DELETE_ATTEMPTED),
            ).fetchone()
            if row is None:
                return
            final = final_copy(_BODY.validate_json(row["body"]), line, self._max_text)
            connection.execute(
                """
                UPDATE messages
                SET delivery = ?, slot = NULL, final_body = ?, refusal = COALESCE(refusal, ?)
                WHERE id = ?
                """,
                (Delivery.SENT, _BODY.dump_json(final).decode(), reason, row["id"]),
            )

    def undo_deletion(self, message_id: int) -> None:
        """Put a copy back to sent after a transient failure, so the next tick tries again.

        Only a copy this journal began to replace is put back: it has a slot and its body is kept.
        A copy whose body a secret deletion dropped is left as that path recorded it.
        """
        self._database.connection.execute(
            """
            UPDATE messages SET delivery = ?
            WHERE id = ? AND direction = ? AND delivery = ?
              AND slot IS NOT NULL AND body IS NOT NULL
            """,
            (Delivery.SENT, message_id, Direction.OUT, Delivery.DELETE_ATTEMPTED),
        )

    def confirm_deletion(self, message_id: int) -> None:
        self._messages.confirm_deletion(message_id)
