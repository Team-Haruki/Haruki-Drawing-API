"""Shared chart-level typography for music and score images."""

from typing import Literal

from src.sekai.base.chrome import ink
from src.sekai.base.paint_types import WHITE
from src.sekai.base.plot import Frame, TextBox, TextStyle, Widget
from src.settings import DEFAULT_BOLD_FONT, DEFAULT_HEAVY_FONT


def music_level_box(
    label: str,
    font_size: int,
    size: tuple[int, int] | None = None,
    *,
    overflow: Literal["clip", "shrink"] = "shrink",
) -> Widget:
    """Center the level in its badge and overlay a plus in the top-right corner."""

    mark_size = max(12, round(font_size * 0.6))

    def level_text(text: str) -> TextBox:
        style = TextStyle(DEFAULT_BOLD_FONT, font_size, WHITE)
        box = ink(TextBox(text, style, wrap=False, overflow=overflow)).set_content_align("c")
        if size:
            return box.set_size(size)
        # The text owns the padding so the corner extends into the gutter.
        return box.set_padding((mark_size, font_size // 4))

    if not label.endswith("+"):
        return level_text(label)

    # Source Han Sans lacks U+207A. Center the ordinary plus inside a small
    # square anchored to the badge, independently of the width of the digits.
    mark_style = TextStyle(DEFAULT_HEAVY_FONT, mark_size, WHITE)
    # Limit the corner to the space above the digits in short, wide badges.
    corner = round(0.75 * min(font_size, size[1] / 2)) if size else round(0.75 * font_size)
    with Frame().set_content_align("rt") as badge:
        level_text(label[:-1])
        ink(TextBox("+", mark_style, wrap=False)).set_padding(0).set_size((corner, corner)).set_content_align("c")
    return badge
