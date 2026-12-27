"""TMP 3.0.6 line alignment, <align> / <margin> / <width> tags, CR and the percent fixed point.

Expected values follow TMPro_UGUI_Private.GenerateTextMesh (phase I line bookkeeping and phase II
justificationOffset) and TMP_Text.ValidateHtmlTag; the layouts were also checked against Unity's own
TMP characterInfo on the custom-profile fonts.
"""

from __future__ import annotations

from dataclasses import replace
import math

import pytest

from src.sekai.profile.custom_profile.renderer import (
    FIRST_MASTER_TEXT_COLOR,
    PNGRenderer,
    data_alpha,
    tmp_frame_fixed_point,
)
from src.sekai.profile.custom_profile.svg import (
    TextBreak,
    TextRun,
    TextStyle,
    TMPMarginLength,
    parse_tmp_text,
    tmp_text_width,
)
from src.sekai.profile.custom_profile.tmp_alignment import (
    AlignCharacter,
    csharp_is_control,
    csharp_is_separator,
    csharp_is_white_space,
    tmp_justification_offsets,
    tmp_line_alignment_infos,
    tmp_visible_branch,
)

BASE = TextStyle(
    color="#ffffff",
    alpha=1.0,
    size=40.0,
    scale_x=1.0,
    cspace=0.0,
    mspace=None,
    indent=0.0,
    line_indent=0.0,
    line_height=None,
    rotate=0.0,
    voffset=0.0,
    mark_color=None,
    bold=False,
    italic=False,
    underline=False,
    strike=False,
)


def _runs(text: str) -> list[TextRun | TextBreak]:
    return [token for token in parse_tmp_text(text, BASE) if isinstance(token, (TextRun, TextBreak))]


def _style_of(text: str, char: str) -> TextStyle:
    for token in _runs(text):
        if isinstance(token, TextRun) and char in token.text:
            return token.style
    raise AssertionError(f"{char!r} not in {text!r}")


def _chars(lines: list[list[tuple[str, float]]], style: TextStyle = BASE) -> list[AlignCharacter]:
    """Characters of monospaced 10 px glyphs: (char, pen start) per line; a break closes each line."""

    out: list[AlignCharacter] = []
    for line_number, line in enumerate(lines):
        for char, x in line:
            advance = 0.0 if char in "\n\u2028" else 10.0
            out.append(AlignCharacter(len(out), char, line_number, x + advance, x, x + advance, style))
    return out


# --- tag parsing -------------------------------------------------------------------------------


def test_align_tag_pushes_and_pops_the_justification_stack() -> None:
    text = "<ALIGN=right>a<align=center>b</align>c</align>d"
    assert _style_of(text, "a").justify == "right"
    assert _style_of(text, "b").justify == "center"
    assert _style_of(text, "c").justify == "right"
    # </align> never pops below the default (the text component's own alignment).
    assert _style_of(text, "d").justify is None
    # Tag names are case-insensitive, values are not (Unity leaves <align=Center> left-aligned).
    assert _style_of("<align=Center>a", "a").justify is None
    assert _style_of("<ALIGN=CENTER>a", "a").justify is None


def test_align_stack_drops_pushes_beyond_sixteen_slots() -> None:
    # The default fills slot 0; once 15 more are pushed, Add is ignored but the tag still sets
    # m_lineJustification, so </align> returns to the last value that fitted.
    text = "<align=right>" * 15 + "<align=center>x</align>y"
    assert _style_of(text, "x").justify == "center"
    assert _style_of(text, "y").justify == "right"


def test_width_tag_takes_pixels_or_percent_and_rejects_em() -> None:
    assert _style_of("<width=120>a", "a").text_width == 120
    pct = _style_of("<width=50%>a", "a")
    assert pct.text_width is None
    assert pct.text_width_percent == pytest.approx(0.5)
    assert tmp_text_width(pct.text_width, pct.text_width_percent, 300) == pytest.approx(150)
    em = _style_of("<width=2em>a", "a")
    assert em.text_width is None
    assert em.text_width_percent is None
    closed = _style_of("<width=80>a</width>b", "b")
    assert closed.text_width is None
    assert closed.text_width_percent is None


def test_margin_tag_forms() -> None:
    both = _style_of("<margin=30>a", "a")
    assert both.margin_left.resolve(500) == both.margin_right.resolve(500) == 30
    em = _style_of("<margin=1em>a", "a")
    assert em.margin_left.resolve(500) == pytest.approx(40)
    attrs = _style_of("<margin left=20 right=40>a", "a")
    assert (attrs.margin_left.resolve(0), attrs.margin_right.resolve(0)) == (20, 40)
    negative = _style_of("<margin=-20>a", "a")
    assert negative.margin_left.resolve(500) == 0
    only_left = _style_of("<margin-left=12>a", "a")
    assert only_left.margin_left.resolve(0) == 12
    assert only_left.margin_right is None
    cleared = _style_of("<margin=30>a</margin>b", "b")
    assert cleared.margin_left is None
    assert cleared.margin_right is None


def test_margin_percent_resolves_against_margin_width_less_the_width_tag() -> None:
    plain = _style_of("<margin=10%>a", "a")
    assert plain.margin_left.resolve(400) == pytest.approx(40)
    # (m_marginWidth - m_width) * 10 / 100, with m_width as it stood when the tag was read.
    with_width = _style_of("<width=200><margin=10%>a", "a")
    assert with_width.margin_left.resolve(400) == pytest.approx(20)
    assert TMPMarginLength(10, percent=True, width_px=500).resolve(400) == 0


def test_margin_attribute_list_keeps_values_read_before_an_invalid_one() -> None:
    # ConvertToFloat skips letters ("abc" is 0); only a value above 32767 rejects the tag.
    style = _style_of("<margin left=15 right=99999>a", "a")
    assert style.margin_left.resolve(0) == 15
    assert style.margin_right is None


def test_line_breaks_keep_their_character() -> None:
    breaks = [token.char for token in _runs("a\nb\u2028c\u2029d\x0be") if isinstance(token, TextBreak)]
    assert breaks == ["\n", "\u2028", "\u2029", "\x0b"]


def test_carriage_return_stays_a_character() -> None:
    text = "".join(token.text for token in _runs("ab\rcd") if isinstance(token, TextRun))
    assert text == "ab\rcd"
    assert any(isinstance(token, TextRun) and "\r\n" in token.text for token in _runs("a\r\nb")) or any(
        isinstance(token, TextRun) and token.text.endswith("\r") for token in _runs("a\r\nb")
    )


# --- C# character classes -----------------------------------------------------------------------


def test_csharp_character_classes() -> None:
    assert csharp_is_white_space("\u2028")
    assert csharp_is_white_space("\x85")
    assert not csharp_is_white_space("\u200b")
    assert csharp_is_separator(" ")
    assert csharp_is_separator("\u2028")
    assert not csharp_is_separator("\t")
    assert csharp_is_control("\n")
    assert not csharp_is_control("\u2028")
    assert tmp_visible_branch("\t")
    assert not tmp_visible_branch(" ")
    assert not tmp_visible_branch("\xa0")


# --- phase I / phase II ---------------------------------------------------------------------------


def _offsets(chars: list[AlignCharacter], line_count: int, base: str, margin_width: float) -> list[float]:
    lines = tmp_line_alignment_infos(chars, line_count, base, margin_width, lambda style: 0.0)
    return tmp_justification_offsets(chars, lines)


def test_left_center_right_use_max_advance_inside_the_text_area() -> None:
    chars = _chars([[("a", 0), ("b", 10), ("\n", 20)], [("c", 0)]])
    area = 100 + 0.0001
    assert _offsets(chars, 2, "left", 100) == [0.0] * 4
    assert _offsets(chars, 2, "center", 100) == pytest.approx([area / 2 - 10] * 3 + [area / 2 - 5])
    assert _offsets(chars, 2, "right", 100) == pytest.approx([area - 20] * 3 + [area - 10])


def test_line_alignment_comes_from_the_last_non_break_character() -> None:
    style_right = replace(BASE, justify="right")
    chars = _chars([[("a", 0), ("b", 10)]])
    chars[1] = replace(chars[1], style=style_right)
    lines = tmp_line_alignment_infos(chars, 1, "left", 100, lambda style: 0.0)
    assert lines[0].alignment == "right"
    # A tag before the line feed: the LF itself does not pick the alignment.
    chars = _chars([[("a", 0), ("\n", 10)], [("b", 0)]])
    chars[1] = replace(chars[1], style=style_right)
    lines = tmp_line_alignment_infos(chars, 2, "left", 100, lambda style: 0.0)
    assert lines[0].alignment == "left"


def test_justified_spreads_the_gap_over_separators_and_letters() -> None:
    chars = _chars([[("a", 0), (" ", 10), ("b", 20), ("\u2028", 30)], [("c", 0)]])
    offsets = _offsets(chars, 2, "justified", 100)
    gap = 100.0001 - 30
    # one space: 60 % of the gap on it, 40 % shared by the visible characters after the first.
    assert offsets[0] == 0
    assert offsets[1] == pytest.approx(gap * 0.6)
    assert offsets[2] == pytest.approx(gap * 0.6 + gap * 0.4)
    # last line is not justified (justified, not flush)
    assert offsets[4] == 0


def test_justified_does_not_stretch_a_line_ending_in_a_line_feed_but_flush_does() -> None:
    chars = _chars([[("a", 0), (" ", 10), ("b", 20), ("\n", 30)], [("c", 0)]])
    assert _offsets(chars, 2, "justified", 100)[:3] == [0.0, 0.0, 0.0]
    flush = _offsets(chars, 2, "flush", 100)
    assert flush[2] == pytest.approx(100.0001 - 30)


def test_width_tag_limits_the_text_area() -> None:
    style = replace(BASE, text_width=50.0)
    chars = _chars([[("a", 0), ("b", 10)]], style)
    lines = tmp_line_alignment_infos(chars, 1, "right", 300, lambda s: 0.0)
    assert lines[0].width == 50
    assert tmp_justification_offsets(chars, lines) == pytest.approx([30.0, 30.0])


def test_margins_shift_and_narrow_the_line() -> None:
    style = replace(BASE, margin_left=TMPMarginLength(20), margin_right=TMPMarginLength(30))
    chars = _chars([[("a", 0), ("b", 10)]], style)
    lines = tmp_line_alignment_infos(chars, 1, "right", 200, lambda s: 0.0)
    assert (lines[0].margin_left, lines[0].margin_right) == (20, 30)
    assert lines[0].width == pytest.approx(200.0001 - 50)
    assert tmp_justification_offsets(chars, lines)[0] == pytest.approx(20 + 150.0001 - 20)


# --- renderer pieces ------------------------------------------------------------------------------


def test_unknown_color_id_falls_back_to_the_first_master_color() -> None:
    renderer = object.__new__(PNGRenderer)
    renderer.colors = {1: "#444466", 5: "#ff0000"}
    assert renderer.master_color(5) == "#ff0000"
    assert renderer.master_color(999) == FIRST_MASTER_TEXT_COLOR
    assert renderer.master_color(None) == FIRST_MASTER_TEXT_COLOR


def test_shape_alpha_defaults_to_zero_and_is_clamped() -> None:
    assert data_alpha({}, "alpha") == 0
    assert data_alpha({"alpha": None}, "alpha") == 0
    assert data_alpha({"alpha": "x"}, "alpha") == 0
    assert data_alpha({"alpha": 0.25}, "alpha") == 0.25
    assert data_alpha({"alpha": 3}, "alpha") == 1
    assert data_alpha({"alpha": -1}, "alpha") == 0


def test_frame_fixed_point_converges_like_repeated_layout_frames() -> None:
    # preferred(W) = 100 + 0.2 W, rect = preferred + 64: W* = 164 / 0.8
    assert tmp_frame_fixed_point(lambda w: 164 + 0.2 * w, 200.0, 10_000) == pytest.approx(205, abs=0.01)
    # f(W) rising as fast as W: the rect grows every frame, without bound.
    assert tmp_frame_fixed_point(lambda w: w + 10, 200.0, 5000) == 5000
    assert tmp_frame_fixed_point(lambda w: None, 123.0, 5000) == 123.0
    assert not math.isnan(tmp_frame_fixed_point(lambda w: 300.0, 200.0, 5000))
