"""Render SVG drawings to PNG with resvg."""

import resvg_py

from shikiri_yaku.ports import SketchError


class SvgRenderer:
    """Render SVG bytes using the host's system fonts."""

    def render(self, svg: str) -> bytes:
        try:
            return resvg_py.svg_to_bytes(svg_string=svg)
        except Exception as error:
            raise SketchError from error
