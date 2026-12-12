"""The tool adapters this build includes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Protocol

if TYPE_CHECKING:
    from pydantic import BaseModel

    from shikiri_yaku.ports import Tool, ToolContext


class ToolFactory(Protocol):
    options: type[BaseModel]

    def create(self, options: BaseModel, context: ToolContext) -> Tool: ...


TOOLS: Final[dict[str, ToolFactory]] = {}
