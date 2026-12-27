"""TMP 3.0.6 underline / strikethrough / highlight rules.

Expected geometry comes from TextMeshProUGUI (Unity 2022.3.62f2, TMP 3.0.6) laying out the same
strings with the game's JP font face values: underlineOffset -7.5, strikethroughOffset 16.8
(Rodin), element scale 1.28 at 48 px, baseline -36.48.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from src.sekai.profile.custom_profile import renderer as renderer_mod
from src.sekai.profile.custom_profile.svg import TextRun, TextStyle, parse_tmp_text
from src.sekai.profile.custom_profile.tmp_decorations import (
    DecorationCharacter,
    HighlightDecoration,
    LineDecoration,
    tmp_decorations,
)
from src.sekai.profile.custom_profile.tmp_markup import tmp_attribute_parameters

WHITE = (255, 255, 255, 255)
BASE_LINE = -36.48
SCALE = 1.28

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


def _char(char, left, right, *, line=0, baseline=BASE_LINE, scale=SCALE, size=48.0, **flags):
    return DecorationCharacter(
        char=char,
        line=line,
        underline=flags.get("underline", False),
        underline_color=flags.get("underline_color", WHITE),
        strike=flags.get("strike", False),
        strike_color=flags.get("strike_color", WHITE),
        highlight=flags.get("highlight"),
        scale=scale,
        point_size=size,
        left=left,
        right=right,
        baseline=baseline,
        ascender=baseline + 66.0 * scale,
        descender=baseline - 9.0 * scale,
        font_key=flags.get("font", "rodin"),
        strikethrough_offset=flags.get("strike_offset", 16.8),
    )


def _run(chars, underline_offset=-7.5):
    last: dict[int, int] = {}
    last_visible: dict[int, int] = {}
    for index, ch in enumerate(chars):
        last[ch.line] = index
        if not ch.char.isspace():
            last_visible[ch.line] = index
    for line in last:
        last_visible.setdefault(line, -1)
    return tmp_decorations(chars, [not c.char.isspace() for c in chars], last, last_visible, underline_offset)


def test_underline_spans_first_left_to_last_right_below_the_baseline() -> None:
    # "<u>Hello World</u>": oracle quad 0 starts at H's bottomLeft.x, the end quad finishes at d's topRight.x.
    chars = [_char(c, -306.71 + i * 50, -250 + i * 50, underline=True) for i, c in enumerate("Hello Worl")]
    chars.append(_char("d", 179.35, 244.63, underline=True))
    (bar,) = _run(chars)
    assert isinstance(bar, LineDecoration)
    assert bar.kind == "underline"
    assert (bar.start_x, bar.end_x) == (-306.71, 244.63)
    assert bar.y == pytest.approx(BASE_LINE - 7.5 * SCALE)  # -46.08
    assert bar.max_scale == SCALE


def test_underline_closed_after_a_trailing_space_runs_through_that_space() -> None:
    # "<u>trail </u>x": the underline ends at the space's topRight (oracle 23.87), not at 'l'.
    chars = [_char(c, float(i * 30), float(i * 30 + 20), underline=True) for i, c in enumerate("trail")]
    chars.append(_char(" ", 8.51, 23.87, underline=True))
    chars.append(_char("x", 41.15, 107.29))
    (bar,) = _run(chars)
    assert bar.end_x == 23.87


def test_underline_ending_the_line_stops_at_the_last_visible_character() -> None:
    chars = [_char(c, float(i * 30), float(i * 30 + 20), underline=True) for i, c in enumerate("end")]
    chars += [_char(" ", 100.0, 110.0, underline=True), _char(" ", 120.0, 130.0, underline=True)]
    (bar,) = _run(chars)
    assert bar.end_x == 80.0


def test_underline_colour_change_splits_and_nested_close_falls_back_to_default() -> None:
    styles = [
        run.style
        for run in parse_tmp_text("<u color=#FF0000>a<u color=#00FF00>b</u>c</u>d", BASE)
        if isinstance(run, TextRun)
    ]
    assert [s.underline for s in styles] == [True, True, True, False]
    # TMP pops m_underlineColorStack twice per </u>: 'c' keeps the underline in the default colour.
    assert [s.underline_color for s in styles[:3]] == ["#ff0000ff", "#00ff00ff", "#ffffffff"]
    chars = [
        _char(text, float(i * 40), float(i * 40 + 30), underline=style.underline, underline_color=color)
        for i, (text, style, color) in enumerate(
            zip("abcd", styles, [(255, 0, 0, 255), (0, 255, 0, 255), WHITE, WHITE], strict=True)
        )
    ]
    bars = _run(chars)
    assert [bar.color for bar in bars] == [(255, 0, 0, 255), (0, 255, 0, 255), WHITE]
    assert [(bar.start_x, bar.end_x) for bar in bars] == [(0.0, 30.0), (40.0, 70.0), (80.0, 110.0)]


def test_strikethrough_splits_where_the_baseline_or_size_changes() -> None:
    # "<s>ab<voffset=20>cd</voffset>ef</s>": three segments, the middle one 20 higher.
    chars = []
    for i, c in enumerate("abcdef"):
        baseline = BASE_LINE + (20.0 if c in "cd" else 0.0)
        chars.append(_char(c, float(i * 40), float(i * 40 + 30), baseline=baseline, strike=True))
    bars = _run(chars)
    assert [(bar.start_x, bar.end_x) for bar in bars] == [(0.0, 70.0), (80.0, 150.0), (160.0, 230.0)]
    assert [bar.y for bar in bars] == pytest.approx(
        [BASE_LINE + 16.8 * SCALE, BASE_LINE + 20.0 + 16.8 * SCALE, BASE_LINE + 16.8 * SCALE]
    )


def test_strikethrough_uses_each_characters_own_font_offset() -> None:
    chars = [_char("a", 0.0, 30.0, strike=True, strike_offset=12.8, font="fallback")]
    chars.append(_char("b", 40.0, 70.0, strike=True, strike_offset=12.8, font="fallback"))
    (bar,) = _run(chars)
    assert bar.y == pytest.approx(BASE_LINE + 12.8 * SCALE)


def test_highlight_colour_transition_meets_halfway_between_characters() -> None:
    # "<mark>ab</mark><mark=#0000FF80>cd</mark>": oracle rects [-152.295, -31.715] and [-31.715, 85.405].
    yellow = ((255, 255, 0, 64), (0.0, 0.0, 0.0, 0.0))
    blue = ((0, 0, 255, 128), (0.0, 0.0, 0.0, 0.0))
    chars = [
        _char("a", -152.295, -84.995, highlight=yellow),
        _char("b", -92.675, -28.255, highlight=yellow),
        _char("c", -35.175, 27.805, highlight=blue),
        _char("d", 20.125, 85.405, highlight=blue),
    ]
    first, second = _run(chars)
    assert isinstance(first, HighlightDecoration)
    assert (first.x0, first.x1) == pytest.approx((-152.295, -31.715))
    assert (second.x0, second.x1) == pytest.approx((-31.715, 85.405))
    assert (first.y0, first.y1) == pytest.approx((BASE_LINE - 9.0 * SCALE, BASE_LINE + 66.0 * SCALE))
    assert (first.color, second.color) == ((255, 255, 0, 64), (0, 0, 255, 128))


def test_highlight_padding_attribute_is_a_percentage_of_the_font_size() -> None:
    (run,) = [r for r in parse_tmp_text('<mark padding="10,20,30,40">pad</mark>', BASE) if isinstance(r, TextRun)]
    assert run.style.mark_padding == pytest.approx((4.0, 8.0, 12.0, 16.0))
    pad = ((255, 255, 0, 64), run.style.mark_padding)
    (rect,) = _run([_char("p", 0.0, 30.0, highlight=pad), _char("d", 40.0, 70.0, highlight=pad)])
    assert (rect.x0, rect.x1) == pytest.approx((-4.0, 78.0))


def test_spaces_only_draw_nothing() -> None:
    assert _run([_char(" ", float(i * 30), float(i * 30 + 15), underline=True) for i in range(3)]) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("<u color=#00FF00>ab</u>", "#00ff00ff"),
        ("<alpha=#80><u color=#FF0000FF>ab</u>", "#ff000080"),
        ("<alpha=#80><u>ab</u>", "#ffffff80"),
        ("<u>ab<color=red>cd</color></u>", "#ffffffff"),
    ],
)
def test_underline_colour_is_fixed_when_the_tag_opens(text: str, expected: str) -> None:
    styles = [r.style for r in parse_tmp_text(text, BASE) if isinstance(r, TextRun)]
    assert {s.underline_color for s in styles} == {expected}


def test_strike_colour_attribute() -> None:
    (run,) = [r for r in parse_tmp_text("<s color=#0000FF>abc</s>", BASE) if isinstance(r, TextRun)]
    assert (run.style.strike, run.style.strike_color) == (True, "#0000ffff")


def test_attribute_parameters_follow_get_attribute_parameters() -> None:
    assert tmp_attribute_parameters("x10,20,30,40", 1, 11) == [10.0, 20.0, 30.0, 40.0]
    assert tmp_attribute_parameters("x10, 20, 30, 40", 1, 14) == [10.0, 20.0, 30.0, 40.0]
    # A trailing comma yields a fifth (zero) value, so <mark padding="..,"> is rejected.
    assert len(tmp_attribute_parameters("x10,20,30,40,", 1, 12)) == 5


def test_voffset_moves_the_character_quad(tmp_path: Path, monkeypatch) -> None:
    renderer = renderer_mod.PNGRenderer.__new__(renderer_mod.PNGRenderer)
    metrics = renderer_mod.TMPGlyphMetrics(
        width=6,
        height=8,
        bearing_x=1,
        bearing_y=7,
        advance=6,
        rect_x=0,
        rect_y=0,
        rect_w=0,
        rect_h=0,
        glyph_scale=1.0,
        atlas_index=0,
    )
    monkeypatch.setattr(renderer, "tmp_native_glyph_metrics", lambda *_args, **_kwargs: metrics, raising=False)
    monkeypatch.setattr(renderer, "tmp_native_style_extents", lambda *_args: (9.0, -3.0), raising=False)
    monkeypatch.setattr(renderer, "tmp_native_vertex_padding", lambda *_args: 1.0, raising=False)
    monkeypatch.setattr(renderer, "tmp_native_character_sdf_scale", lambda *_args: 0.5, raising=False)
    monkeypatch.setattr(renderer, "tmp_native_next_x_advance", lambda *_args: 20.0, raising=False)
    monkeypatch.setattr(renderer, "tmp_native_layout_advance_scale_x", lambda *_args: 1.0, raising=False)
    monkeypatch.setattr(renderer, "tmp_native_vertex_scale_x", lambda *_args: 1.0, raising=False)
    monkeypatch.setattr(renderer, "tmp_native_character_info_x_advance", lambda *_args: 20.0, raising=False)
    monkeypatch.setattr(renderer, "tmp_native_visible_character", lambda char: True, raising=False)

    def layout(voffset):
        style = replace(BASE, voffset=voffset)
        info, *_ = renderer.tmp_native_layout_character(
            "A", style, "font", tmp_path / "f.ttf", 0, 0, 0.0, 0.0, 0, -999, 999, 0, "mesh", 1.0, 0.0
        )
        return info

    flat, raised = layout(0.0), layout(20.0)
    # TMP: top_left.y = (bearingY + padding) * scale - m_lineOffset + m_baselineOffset.
    assert raised.top_left_y - flat.top_left_y == 20.0
    assert raised.bottom_left_y - flat.bottom_left_y == 20.0
    assert (raised.raw_top_y, raised.raw_bottom_y) == (flat.raw_top_y, flat.raw_bottom_y)
