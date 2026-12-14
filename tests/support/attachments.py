"""Fakes for the files an owner attaches and the pictures an Expert asks for."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Final

from shikiri_yaku.ports import ChannelRefusedError, ChannelUnavailableError, SketchError

if TYPE_CHECKING:
    from collections.abc import Mapping

PNG: Final = b"\x89PNG\r\n\x1a\n" + b"fake picture"
REFUSAL: Final = "fake refusal"
OUTAGE: Final = "fake outage"


class FakeDownloads:
    """Serves the bytes of each file id. A refused id is refused; an unavailable one fails once."""

    def __init__(
        self,
        files: Mapping[str, bytes] | None = None,
        *,
        refused: frozenset[str] = frozenset(),
        unavailable: frozenset[str] = frozenset(),
    ) -> None:
        self.files = dict(files or {})
        self.refused = refused
        self.unavailable = set(unavailable)
        self.fetched: list[str] = []

    async def fetch(self, file_id: str) -> bytes:
        self.fetched.append(file_id)
        if file_id in self.refused:
            raise ChannelRefusedError(REFUSAL)
        if file_id in self.unavailable:
            self.unavailable.discard(file_id)
            raise ChannelUnavailableError(OUTAGE)
        return self.files[file_id]


class FakeRenderer:
    """Returns a fake PNG, or refuses the drawing."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.drawings: list[str] = []

    def render(self, svg: str) -> bytes:
        self.drawings.append(svg)
        if self.fail:
            raise SketchError
        return PNG


class HeldDownloads(FakeDownloads):
    """Starts a download and finishes it only once `release` is set."""

    def __init__(self, files: Mapping[str, bytes]) -> None:
        super().__init__(files)
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def fetch(self, file_id: str) -> bytes:
        self.started.set()
        await self.release.wait()
        return await super().fetch(file_id)
