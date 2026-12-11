"""The copies a newer copy replaced, and the journal of their deletion.

A copy is superseded when a newer copy has been sent in its place: the same slot, signal and place,
or, for a pull request's review, a review of the same project and URL. Its deletion is journaled
before the platform is asked. A copy the platform will not delete keeps its text and is edited to
the line that says it was replaced; an attempt cut short by a crash or a transient failure is tried
again.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from shikiri_yaku.domain.outbound import FORWARD_KEY, REMINDERS_STOPPED_LINE, REVIEW_KEY
from shikiri_yaku.domain.signal import Kind
from shikiri_yaku.journal.final_edits import final_copy
from shikiri_yaku.journal.messages import Delivery, Direction
from shikiri_yaku.ports import Message, SentCopy

if TYPE_CHECKING:
    from shikiri_yaku.journal.database import Database
    from shikiri_yaku.journal.messages import MessageStore

_BODY = TypeAdapter(Message)


class JournalReplacements:
    """The journal side of the Replacements port: supersession is computed here, in SQL.

    Only copies that show as live are superseded: a sent copy with a body, and either no final state
    or the reminders-stopped line, which a tap leaves on a copy still shown. A copy with any other
    final state is finished by the CopyEditor instead.

    A review copy has no slot. Its pull request is the identity: a copy keyed as a review of a
    later signal for the same project and URL replaces it, so reminders and other notices cannot
    replace it or be replaced. Older forwarded review copies with recorded pull requests count;
    every other slot needs the same signal.

    An attempt that a crash cut short stays attempted and is superseded again. The ticks run one
    after another and resolve every attempt they start, so an attempt found at the start of a tick
    can only come from a crash.
    """

    def __init__(self, database: Database, messages: MessageStore, *, max_text: int) -> None:
        self._database = database
        self._messages = messages
        self._max_text = max_text

    def superseded(self) -> list[SentCopy]:
        rows = self._database.connection.execute(
            """
            SELECT old.id, old.platform_message_id FROM messages AS old
            WHERE old.direction = :out AND old.delivery IN (:sent, :attempted)
              AND old.body IS NOT NULL
              AND (old.final_body IS NULL OR old.final_line = :stopped)
              AND (
                (old.slot IS NOT NULL AND EXISTS (
                    SELECT 1 FROM messages AS newer
                    WHERE newer.id > old.id AND newer.direction = :out AND newer.delivery = :sent
                      AND newer.slot = old.slot AND newer.signal_number IS old.signal_number
                      AND newer.channel = old.channel AND newer.place = old.place
                ))
                OR EXISTS (
                    SELECT 1 FROM messages AS newer
                    JOIN signals AS old_signal ON old_signal.number = old.signal_number
                    JOIN signals AS newer_signal ON newer_signal.number = newer.signal_number
                    WHERE newer.id > old.id AND newer.direction = :out AND newer.delivery = :sent
                      AND old_signal.kind = :review AND newer_signal.kind = :review
                      AND newer_signal.number > old_signal.number
                      AND newer_signal.project = old_signal.project
                      AND newer_signal.pr_url = old_signal.pr_url
                      AND old.notice_key IN (
                          :review_key || ':' || old_signal.number,
                          :forward_key || ':' || old_signal.number
                      )
                      AND newer.notice_key = :review_key || ':' || newer_signal.number
                      AND newer.channel = old.channel AND newer.place = old.place
                )
              )
            ORDER BY old.id
            """,
            {
                "out": Direction.OUT,
                "sent": Delivery.SENT,
                "attempted": Delivery.DELETE_ATTEMPTED,
                "stopped": REMINDERS_STOPPED_LINE,
                "review": Kind.PR_REVIEW,
                "forward_key": FORWARD_KEY,
                "review_key": REVIEW_KEY,
            },
        ).fetchall()
        return [SentCopy(row["id"], row["platform_message_id"]) for row in rows]

    def begin_deletion(self, message_id: int) -> None:
        self._database.connection.execute(
            """
            UPDATE messages SET delivery = ?
            WHERE id = ? AND direction = ? AND delivery IN (?, ?)
            """,
            (
                Delivery.DELETE_ATTEMPTED,
                message_id,
                Direction.OUT,
                Delivery.SENT,
                Delivery.DELETE_ATTEMPTED,
            ),
        )

    def keep_replaced(self, message_id: int, line: str, reason: str) -> None:
        """Keep the copy as its final state, with the line and no buttons, and no slot to replace.

        The line is also the copy's final line, so a copy that showed the reminders-stopped line
        is not superseded again. The slot is cleared as well, and the reason of the refusal stays on
        it. No PO notice is queued: nothing the PO sent or saw was refused.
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
                SET delivery = ?, slot = NULL, final_body = ?, final_line = ?,
                    refusal = COALESCE(refusal, ?)
                WHERE id = ?
                """,
                (Delivery.SENT, _BODY.dump_json(final).decode(), line, reason, row["id"]),
            )

    def undo_deletion(self, message_id: int) -> None:
        """Put a copy back to sent after a transient failure, so the next tick tries again.

        Only a copy this journal began to replace is put back: its body is kept. A copy whose body
        a secret deletion dropped is left as that path recorded it.
        """
        self._database.connection.execute(
            """
            UPDATE messages SET delivery = ?
            WHERE id = ? AND direction = ? AND delivery = ? AND body IS NOT NULL
            """,
            (Delivery.SENT, message_id, Direction.OUT, Delivery.DELETE_ATTEMPTED),
        )

    def confirm_deletion(self, message_id: int) -> None:
        self._messages.confirm_deletion(message_id)
