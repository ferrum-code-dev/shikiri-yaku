"""Validate and deliver the drawings in Expert answers."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final
from xml.etree import ElementTree as ET

from shikiri_yaku.app.expert_runs import conversation_directory
from shikiri_yaku.app.expert_turns import queue_expert_notice
from shikiri_yaku.domain.outbound import Purpose
from shikiri_yaku.domain.secrets import secret_form
from shikiri_yaku.ports import Message, SketchError
from shikiri_yaku.settings import EXPERT_SKETCH_MAX_DIMENSION, EXPERT_SVG_MAX_BYTES

if TYPE_CHECKING:
    from pathlib import Path

    from shikiri_yaku.domain.expert import ConversationRecord
    from shikiri_yaku.domain.place import Place
    from shikiri_yaku.ports import Clock, Outbox, Rooms, SketchRenderer

FORBIDDEN_MARKUP: Final = ("<!", "<?")
SVG_NS: Final = "{http://www.w3.org/2000/svg}"
ELEMENTS: Final = frozenset(
    {
        "svg",
        "g",
        "rect",
        "circle",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "path",
        "text",
        "tspan",
        "title",
        "desc",
    }
)
ATTRIBUTES: Final = frozenset(
    {
        "width",
        "height",
        "viewBox",
        "x",
        "y",
        "x1",
        "x2",
        "y1",
        "y2",
        "cx",
        "cy",
        "r",
        "rx",
        "ry",
        "d",
        "points",
        "fill",
        "fill-opacity",
        "fill-rule",
        "stroke",
        "stroke-width",
        "stroke-opacity",
        "stroke-linecap",
        "stroke-linejoin",
        "stroke-dasharray",
        "opacity",
        "transform",
        "font-family",
        "font-size",
        "font-weight",
        "font-style",
        "text-anchor",
        "dominant-baseline",
        "id",
        "version",
    }
)
COMMENT: Final = re.compile(r"<!--.*?-->", re.DOTALL)
DIMENSION: Final = re.compile(r"(?:[0-9]+(?:\.[0-9]+)?)(?:px)?")
WITHHELD: Final = "The sketch was withheld by secret protection."
NOT_DRAWN: Final = "The sketch could not be rendered."
NOT_SAVED: Final = "The sketch could not be saved in this conversation's files."


def sketch_key(event_id: int) -> str:
    """Return the notice key of an answer's sketch."""
    return f"expert:sketch:{event_id}"


class ExpertSketches:
    """Validate, render and journal the sketch of an Expert answer once."""

    def __init__(
        self,
        renderer: SketchRenderer,
        outbox: Outbox,
        clock: Clock,
        *,
        directory: Path,
        rooms: Rooms,
        known_secrets: tuple[str, ...] = (),
    ) -> None:
        self._renderer = renderer
        self._outbox = outbox
        self._clock = clock
        self._directory = directory
        self._rooms = rooms
        self._known_secrets = tuple(secret for secret in known_secrets if secret)

    async def draw(self, conversation: ConversationRecord, event_id: int, svg: str) -> None:
        key = sketch_key(event_id)
        if conversation.room is None or self._outbox.notice_queued(key):
            return
        place = self._rooms.place(conversation.room)
        # keep: a comment is no drawing, and models add one; a bare `<!` stays refused below
        svg = COMMENT.sub("", svg)
        if self._withheld([svg]):
            self._notice(place, WITHHELD, key, conversation.id)
            return
        try:
            texts = _validate(svg)
            if self._withheld(texts):
                self._notice(place, WITHHELD, key, conversation.id)
                return
            png = self._renderer.render(svg)
        except ValueError, SketchError:
            self._notice(place, NOT_DRAWN, key, conversation.id)
            return
        try:
            folder = conversation_directory(self._directory, conversation.id) / "files"
            folder.mkdir(parents=True, exist_ok=True)
            picture = (folder / f"sketch-{event_id}.png").absolute()
            picture.write_bytes(png)
        except OSError:
            self._notice(place, NOT_SAVED, key, conversation.id)
            return
        self._outbox.queue(
            None,
            Purpose.EXPERT,
            [place],
            Message("", photo=str(picture)),
            key=key,
            now=self._clock.now(),
            slot=key,
            conversation_id=conversation.id,
        )

    def _withheld(self, texts: list[str]) -> bool:
        return secret_form(texts) is not None or any(
            secret in text for secret in self._known_secrets for text in texts
        )

    def _notice(self, place: Place, text: str, key: str, conversation_id: int) -> None:
        queue_expert_notice(
            self._outbox,
            self._clock,
            place,
            text,
            key=key,
            slot=key,
            conversation_id=conversation_id,
        )


def _validate(svg: str) -> list[str]:
    if len(svg.encode("utf-8")) > EXPERT_SVG_MAX_BYTES or any(
        mark in svg for mark in FORBIDDEN_MARKUP
    ):
        raise ValueError
    try:
        root = ET.fromstring(svg)  # noqa: S314
    except ET.ParseError:
        raise ValueError from None
    if root.tag != SVG_NS + "svg":
        raise ValueError
    for name in ("width", "height"):
        dimension = root.get(name, "")
        if (
            not DIMENSION.fullmatch(dimension)
            or not 0 < float(dimension.removesuffix("px")) <= EXPERT_SKETCH_MAX_DIMENSION
        ):
            raise ValueError
    texts: list[str] = []
    for element in root.iter():
        if not element.tag.startswith(SVG_NS) or element.tag[len(SVG_NS) :] not in ELEMENTS:
            raise ValueError
        for name, value in element.attrib.items():
            if name not in ATTRIBUTES or any(
                char in value for char in ("\\", "(", ")", ":", "/", "@")
            ):
                raise ValueError
            texts.append(value)
        texts.extend((element.text or "", element.tail or ""))
    texts.append("".join(root.itertext()))
    return texts
