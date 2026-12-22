"""Shared chart-level typography for music and score images."""

from typing import Literal

from src.sekai.base.paint_types import WHITE
from src.sekai.base.plot import HSplit, TextBox, TextStyle, Widget
from src.settings import DEFAULT_BOLD_FONT, DEFAULT_HEAVY_FONT


def music_level_box(
    label: str,
    font_size: int,
    size: tuple[int, int] | None = None,
    *,
    overflow: Literal["clip", "shrink"] = "shrink",
) -> Widget:
    """Keep the digits full-size and place a small plus at their upper right."""
    style = TextStyle(DEFAULT_BOLD_FONT, font_size, WHITE)
    if not label.endswith("+"):
        box = TextBox(label, style, wrap=False, overflow=overflow).set_content_align("c")
        return box.set_size(size) if size else box

    # Source Han Sans lacks U+207A. The heavier weight keeps the small mark
    # legible after downscaling, including on the 18 px brief-list labels.
    mark_style = TextStyle(DEFAULT_HEAVY_FONT, max(12, round(font_size * 0.6)), WHITE)
    with HSplit(sep=0, item_align="t").set_padding(2).set_content_align("c") as group:
        number = TextBox(label[:-1], style, wrap=False, overflow=overflow).set_padding(0)
        mark = TextBox("+", mark_style, wrap=False).set_padding(0)
        mark.set_text_offset((0, -2))

    if size:
        # Reserve the suffix even for unusually long custom chart levels.
        available = size[0] - 2 * group.h_padding - mark._get_content_size()[0]
        number.set_w(min(number._get_content_size()[0], available))
        group.set_size(size)
    return group
