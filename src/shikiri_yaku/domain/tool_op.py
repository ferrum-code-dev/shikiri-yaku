"""Durable description of a tool command."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

from shikiri_yaku.domain.place import Place  # noqa: TC001 -- Pydantic evaluates this annotation


class ToolCommandPayload(BaseModel):
    """The request and destination stored before a tool command is issued."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["command", "act"] = "command"
    place: Place
    text: str | None
    delivery_id: str
    response: str | None = None
    signal_number: int | None = None
    item_id: str | None = None
    choice_key: str | None = None
    choice_label: str | None = None


@dataclass(frozen=True, slots=True)
class ToolCommandOp:
    """A tool command and its current journal state."""

    id: int
    project: str
    state: str
    payload: ToolCommandPayload
