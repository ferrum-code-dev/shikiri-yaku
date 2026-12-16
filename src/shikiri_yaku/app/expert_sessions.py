"""Shared session ending for the Expert ladder, endings and withheld turns."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from shikiri_yaku.domain.expert import ExpertSession
    from shikiri_yaku.ports import ExpertRung, Reporter


def rung_for(rungs: Sequence[ExpertRung], session: ExpertSession) -> ExpertRung | None:
    """Return the rung that owns `session`, by index when it still matches, else by provider."""
    if 0 <= session.rung < len(rungs) and rungs[session.rung].provider == session.provider:
        return rungs[session.rung]
    return next((rung for rung in rungs if rung.provider == session.provider), None)


async def end_session(
    rungs: Sequence[ExpertRung],
    session: ExpertSession | None,
    *,
    reporter: Reporter | None,
) -> None:
    """End the agent session, never blocking the caller; an unexpected failure is reported."""
    if session is None:
        return
    rung = rung_for(rungs, session)
    if rung is None:
        return
    try:
        await rung.end_session(session.session_id)
    except Exception as error:  # noqa: BLE001 -- an adapter bug must not block the ending
        if reporter is not None:
            reporter.report(f"expert session end failed for {rung.name}: {type(error).__name__}")
