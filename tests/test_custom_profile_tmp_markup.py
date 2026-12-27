"""TMP 3.0.6 rich-text rules (TMP_Text.ValidateHtmlTag / PopulateTextProcessingArray) as the game applies them."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.sekai.profile.custom_profile import renderer as renderer_mod
from src.sekai.profile.custom_profile.renderer import PNGRenderer, StyledLine, TMPGlyphMetrics
from src.sekai.profile.custom_profile.svg import (
    TMP_POS_SENTINEL,
    TMP_SPACE_SENTINEL,
    TextBreak,
    TextRun,
    TextStyle,
    parse_tmp_text,
)
from src.sekai.profile.custom_profile.tmp_markup import (
    convert_tmp_float,
    preprocess_tmp_text,
    tmp_style_hash,
    tokenize_tmp_tag,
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


def _runs(text: str) -> list[TextRun | str]:
    out: list[TextRun | str] = []
    for token in parse_tmp_text(text, BASE):
        if isinstance(token, TextBreak):
            out.append("\n")
        elif isinstance(token, TextRun):
            out.append(token)
    return out


def _text(text: str) -> str:
    return "".join(item if isinstance(item, str) else item.text for item in _runs(text))


def _only_run(text: str) -> TextRun:
    runs = [item for item in _runs(text) if isinstance(item, TextRun)]
    assert len(runs) == 1, runs
    return runs[0]


def test_style_hash_matches_game_style_sheet_hashes() -> None:
    assert tmp_style_hash("H1") == 2425
    assert tmp_style_hash("Quote") == 93368250
    assert tmp_style_hash("Normal") == -1183493901
    assert tmp_style_hash('"h1"') == 2425


def test_preprocess_replaces_inline_tags_case_insensitively_before_parsing() -> None:
    assert preprocess_tmp_text("a<Br>b<BR>c") == "a\nb\nc"
    assert preprocess_tmp_text("a<nbsp>b<zwsp>c") == "a\u00a0b\u200bc"
    assert preprocess_tmp_text("<br/>") == "<br/>"
    assert preprocess_tmp_text("a\x00b") == "a"
    assert preprocess_tmp_text("<noparse><br></noparse>") == "<noparse>\n</noparse>"


def test_preprocess_expands_game_styles_and_always_drops_style_closers() -> None:
    assert preprocess_tmp_text("<style=C1>x</style>") == "<color=#ffff40>x</color>"
    assert preprocess_tmp_text('<style="c3">x</style>') == "<color=#80A0FF><b>x</color></b>"
    assert preprocess_tmp_text("<style=Nope>x</style>y") == "<style=Nope>xy"
    assert preprocess_tmp_text("x</style>") == "x"


def test_tokenizer_matches_tmp_lexer() -> None:
    tag = tokenize_tmp_tag("<size=50%>", 1)
    assert tag is not None
    assert (tag.name, tag.value(), tag.unit) == ("size", "50", 2)
    assert tokenize_tmp_tag("<b", 1) is None
    assert tokenize_tmp_tag("<a b c>", 1) is None
    spaced = tokenize_tmp_tag("< b>", 1)
    assert spaced is not None
    assert spaced.name == ""


@pytest.mark.parametrize(
    ("chars", "expected"),
    [
        ("size=50", 50.0),
        ("size=+5", 5.0),
        ("size=-5", -5.0),
        ("size=1.5", 1.5),
        ("size=abc", 0.0),
        ("size=1,5", 1.0),
        ("size=40000", None),
    ],
)
def test_convert_to_float_follows_tmp(chars: str, expected: float | None) -> None:
    value = convert_tmp_float(chars, 5, len(chars) - 5)
    assert value == (None if expected is None else pytest.approx(expected))


def test_convert_to_float_rejects_a_tag_without_value() -> None:
    assert convert_tmp_float("size", 0, 0) is None


@pytest.mark.parametrize(
    "text",
    [
        "<Color=red>x",
        "<sIze=50>x",
        "<color=RED>x",
        "<color=#12>x",
        "<alpha=#8>x",
        "</alpha>x",
        "<gradient=a>x",
        "<class=a>x",
        "<table>x",
        "<td>x",
        "</td>x",
        "</br>x",
        "<br/>x",
        "<a href=1>x",
        "<font=Foo>x",
        "<cspace=10%>x",
        "<voffset=10%>x",
        "<space=10%>x",
        "<width=1em>x",
        "<align=Center>x",
        "< b>x",
        "<strikethrough>x",
    ],
)
def test_tags_tmp_rejects_stay_literal(text: str) -> None:
    assert _text(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "<page>x",
        "</a>x",
        "<action>x",
        "<tr>x</tr>",
        "<th>x</th>",
        "<font=default>x",
        "<align=center>x",
        "<margin=10>x",
        "<link=a>x</link>",
        "<nobr>x</nobr>",
    ],
)
def test_tags_tmp_consumes_without_drawing(text: str) -> None:
    assert _text(text) == "x"


def test_tag_names_accept_lowercase_and_allcaps_only() -> None:
    assert _only_run("<SIZE=50>x").style.size == 50.0
    assert _only_run("<B>x").style.bold
    assert _only_run("<b >x").style.bold


def test_size_is_relative_to_the_base_size() -> None:
    assert _only_run("<size=+5>x").style.size == 45.0
    assert _only_run("<size=-5>x").style.size == 35.0
    assert _only_run("<size=50><size=50%>x").style.size == 20.0
    assert _only_run("<size=50><size=2em>x").style.size == 80.0


def test_zero_size_text_is_dropped() -> None:
    assert _text("a<size=0>b</size>c") == "ac"
    assert _text("a<size=abc>b") == "a"


def test_named_colors_set_rgb_and_reset_alpha() -> None:
    assert _only_run("<color=red>x").style.color == "#ff0000"
    assert _only_run('<color="lightblue">x').style.color == "#add8e6"
    assert _only_run("<color=yellow>x").style.color == "#ffeb04"
    run = [r for r in _runs("<alpha=#80>a<#00f>b") if isinstance(r, TextRun)]
    assert run[0].style.alpha == pytest.approx(128 / 255)
    assert run[1].style.alpha == 1.0
    assert _only_run("<#f008>x").style.alpha == pytest.approx(0x88 / 255)


def test_mark_defaults_to_translucent_yellow_and_caps_alpha() -> None:
    assert _only_run("<mark>x").style.mark_color == "#ffff0040"
    assert _only_run("<mark=red>x").style.mark_color == "#ffff0040"
    assert _only_run("<mark=#ff0000>x").style.mark_color == "#ff0000ff"
    assert _only_run("<alpha=#20><mark=#ff0000>x").style.mark_color == "#ff000020"


def test_noparse_keeps_tags_literal_until_its_closer() -> None:
    assert _text("<noparse><b></noparse>x") == "<b>x"
    assert _text("<NOPARSE><size=5></NOPARSE>x") == "<size=5>x"


def test_case_tags_transform_characters() -> None:
    assert _text("<lowercase>ABC</lowercase>D") == "abcD"
    assert _text("<allcaps>abc</allcaps>d") == "ABCd"
    assert _text("<uppercase><lowercase>abc") == "ABC"
    small = [r for r in _runs("<smallcaps>aB") if isinstance(r, TextRun)]
    assert [(r.text, r.style.size) for r in small] == [("A", 32.0), ("B", 40.0)]


def test_line_breaks_follow_tmp() -> None:
    assert _runs("a\u2028b")[1] == "\n"
    assert _runs("a\x0bb")[1] == "\n"
    assert _text("a\\nb") == "a\\nb"


def test_space_tag_emits_an_advance_sentinel() -> None:
    runs = [r for r in _runs("a<space=10>b<space=1em>c<space=0>d") if isinstance(r, TextRun)]
    assert [r.text for r in runs] == ["a", TMP_SPACE_SENTINEL, "b", TMP_SPACE_SENTINEL, "cd"]
    assert runs[1].style.space_advance == 10.0
    assert runs[3].style.space_advance == 40.0


def test_unit_rules_for_layout_tags() -> None:
    assert _only_run("<scale=50%>x").style.scale_x == 50.0
    assert _only_run("<line-height=50%>x").style.line_height_percent == 0.5
    assert _only_run("<line-height=20>x").style.line_height == 20.0
    assert _only_run("<cspace=0.5em>x").style.cspace == 20.0
    runs = [r for r in _runs("<indent=10%>x") if isinstance(r, TextRun)]
    assert [r.text for r in runs] == [TMP_POS_SENTINEL, "x"]
    assert runs[0].style.pos_percent == pytest.approx(0.1)
    assert runs[1].style.indent_percent == pytest.approx(0.1)


def test_indent_tags_move_the_pen_where_they_stand() -> None:
    # TMP: <indent> sets m_xAdvance = indent, <line-indent> adds to it; both also apply to later lines.
    runs = [r for r in _runs("ab<indent=30>c<line-indent=20>d") if isinstance(r, TextRun)]
    assert [r.text for r in runs] == ["ab", TMP_POS_SENTINEL, "c", TMP_SPACE_SENTINEL, "d"]
    assert runs[1].style.pos == 30.0
    assert runs[3].style.space_advance == 20.0
    assert (runs[4].style.indent, runs[4].style.line_indent) == (30.0, 20.0)


def _renderer(tmp_path: Path) -> PNGRenderer:
    fonts = tmp_path / "fonts"
    assets = tmp_path / "asset" / "cn-assets" / "startapp" / "custom_profile"
    fonts.mkdir()
    assets.mkdir(parents=True)
    return PNGRenderer(
        masterdata=None,
        assets=assets,
        fonts=fonts,
        resources={},
        tmp_font_metadata=None,
        shape_sprite_dir=None,
        unity_ui_sprite_dir=None,
        profile_context={},
        region="cn",
    )


def _metrics(advance: float) -> TMPGlyphMetrics:
    return TMPGlyphMetrics(
        width=advance,
        height=7.0,
        bearing_x=0.0,
        bearing_y=6.0,
        advance=advance,
        rect_x=1,
        rect_y=1,
        rect_w=4,
        rect_h=5,
        glyph_scale=1.0,
        atlas_index=0,
    )


def test_space_sentinel_moves_the_pen_without_character_spacing(tmp_path: Path, monkeypatch) -> None:
    renderer = _renderer(tmp_path)
    monkeypatch.setattr(renderer, "glyph_layout_metrics", lambda *_args: _metrics(6.0))
    monkeypatch.setattr(renderer, "tmp_character_spacing_advance", lambda *_args: 1.0)
    space = replace(BASE, space_advance=10.0)

    assert not renderer.tmp_native_visible_character(TMP_SPACE_SENTINEL)
    zero = renderer.tmp_native_glyph_metrics("font", tmp_path / "f.ttf", TMP_SPACE_SENTINEL, space)
    assert zero.advance == 0.0
    assert renderer.tmp_native_next_x_advance(3.0, TMP_SPACE_SENTINEL, space, "font", zero, 1.0, 1.0) == 13.0
    run = TextRun(TMP_SPACE_SENTINEL * 2, space)
    assert renderer.tmp_native_run_advance(run, "font", tmp_path / "f.ttf", 1.0, 1.0) == 20.0


def test_space_run_adds_no_inter_run_spacing_or_extent(tmp_path: Path, monkeypatch) -> None:
    renderer = _renderer(tmp_path)
    monkeypatch.setattr(renderer, "tmp_native_vertex_padding", lambda *_args: 0.0)
    monkeypatch.setattr(
        renderer,
        "tmp_native_run_visual_metrics",
        lambda run, *_args, **_kwargs: renderer_mod.TMPRunVisualMetrics(6.0, 0.0, 6.0, -7.0, 0.0),
    )
    monkeypatch.setattr(renderer, "tmp_native_run_advance", lambda run, *_args, **_kwargs: 10.0)
    monkeypatch.setattr(renderer, "tmp_inter_run_spacing_advance", lambda *_args: 2.0)
    line = StyledLine(
        [TextRun("a", BASE), TextRun(TMP_SPACE_SENTINEL, replace(BASE, space_advance=10.0)), TextRun("b", BASE)],
        BASE,
    )
    metrics, width, _left, _right, _dominant = renderer.tmp_native_measure_line_runs(
        line, "font", tmp_path / "f.ttf", 0, "mesh", 1.0, 0.0, 100
    )
    # a (10) + spacing after a (2) + space run (10) + b (10); nothing after the space run.
    assert [x for _run, x, _w in metrics] == [0.0, 12.0, 22.0]
    assert width == 32.0


def test_percent_line_height_uses_the_face_line_height(tmp_path: Path, monkeypatch) -> None:
    renderer = _renderer(tmp_path)
    asset = SimpleNamespace(line_height=120.0, point_size=100.0, face_scale=1.0)
    monkeypatch.setattr(renderer.tmp_font_library, "active_asset", lambda _name: asset)
    style = replace(BASE, line_height_percent=0.5)
    # 120 * 50 / 100 * 40 / 100 * 1
    assert renderer.tmp_style_line_height(style, "font") == pytest.approx(24.0)
    assert renderer.tmp_style_line_height(replace(BASE, line_height=30.0), "font") == 30.0
    assert renderer.tmp_style_line_height(BASE, "font") is None


def test_pos_tag_emits_a_one_shot_pen_sentinel() -> None:
    runs = [r for r in _runs("a<pos=200>b<pos=10%>c<pos=1em>d</pos>e") if isinstance(r, TextRun)]
    assert [r.text for r in runs] == ["a", TMP_POS_SENTINEL, "b", TMP_POS_SENTINEL, "c", TMP_POS_SENTINEL, "de"]
    assert runs[1].style.pos == 200.0
    assert runs[3].style.pos_percent == pytest.approx(0.1)
    assert runs[5].style.pos == 40.0
    assert runs[2].style.pos is None


def test_pos_sentinel_sets_the_pen_and_resolves_percent(tmp_path: Path) -> None:
    renderer = _renderer(tmp_path)
    target = replace(BASE, pos=200.0)
    zero = renderer.tmp_native_glyph_metrics("font", tmp_path / "f.ttf", TMP_POS_SENTINEL, target)
    assert not renderer.tmp_native_visible_character(TMP_POS_SENTINEL)
    assert renderer.tmp_native_next_x_advance(57.0, TMP_POS_SENTINEL, target, "font", zero, 1.0, 1.0) == 200.0
    line = StyledLine([TextRun(TMP_POS_SENTINEL, replace(BASE, pos=0.0, pos_percent=0.25))], BASE)
    resolved = renderer_mod.resolve_tmp_pos_percent([line], 400.0)
    assert resolved[0].runs[0].style.pos == 100.0
    assert resolved[0].runs[0].style.pos_percent is None


def test_pos_run_moves_the_measured_pen_absolutely(tmp_path: Path, monkeypatch) -> None:
    renderer = _renderer(tmp_path)
    monkeypatch.setattr(renderer, "tmp_native_vertex_padding", lambda *_args: 0.0)
    monkeypatch.setattr(
        renderer,
        "tmp_native_run_visual_metrics",
        lambda run, *_args, **_kwargs: renderer_mod.TMPRunVisualMetrics(6.0, 0.0, 6.0, -7.0, 0.0),
    )
    monkeypatch.setattr(renderer, "tmp_native_run_advance", lambda run, *_args, **_kwargs: 96.0)
    monkeypatch.setattr(renderer, "tmp_inter_run_spacing_advance", lambda *_args: 0.0)
    line = StyledLine([TextRun("a", BASE), TextRun(TMP_POS_SENTINEL, replace(BASE, pos=0.0)), TextRun("b", BASE)], BASE)
    metrics, _width, _left, _right, _dominant = renderer.tmp_native_measure_line_runs(
        line, "font", tmp_path / "f.ttf", 0, "mesh", 1.0, 0.0, 100
    )
    # "<pos=0>" puts the second glyph on top of the first, as real profiles use it for shadows.
    assert [x for _run, x, _w in metrics] == [0.0, 96.0, 0.0]


def test_tab_stop_uses_tab_size_and_face_scale(tmp_path: Path, monkeypatch) -> None:
    renderer = _renderer(tmp_path)
    asset = SimpleNamespace(tab_width=26.0, tab_size=10.0, point_size=75.0, face_scale=2.0)
    monkeypatch.setattr(renderer.tmp_font_library, "active_asset", lambda _name: asset)
    # 26 * 10 * 48 / 75 * 2 (oracle: 332.8)
    assert renderer.tmp_tab_stop("font", replace(BASE, size=48.0)) == pytest.approx(332.8)


def _char(char: str, x_origin: float, advance: float, style: TextStyle = BASE):
    return SimpleNamespace(char=char, x_origin=x_origin, style=style, metrics=SimpleNamespace(advance=advance))


def test_preferred_line_width_is_the_last_visible_characters_text_width(tmp_path: Path) -> None:
    renderer = _renderer(tmp_path)

    def width(chars):
        return renderer.tmp_native_preferred_line_width([], 999.0, "font", tmp_path / "f.ttf", line_characters=chars)

    # Trailing whitespace does not count (oracle: "  lead and trail  " -> 691.4).
    assert width([_char("l", 665.96, 25.44), _char(" ", 691.4, 33.12), _char(" ", 724.52, 33.12)]) == pytest.approx(
        691.4
    )
    # A negative <space> pulls the last glyph back; its advance is the unscaled one (oracle: 153.01).
    assert width(
        [
            _char("█", 0.0, 96.0),
            _char(TMP_SPACE_SENTINEL, 96.0, 0.0),
            _char("◣", 57.0, 96.0, replace(BASE, scale_x=0.18)),
        ]
    ) == pytest.approx(153.0)
    # No visible character: the run sum stays.
    assert width([_char(" ", 0.0, 33.0)]) == 999.0


@pytest.mark.parametrize("char", ["\u200b", "\u2060", "\u200e", "\u200f", "\u061c"])
def test_synthesized_zero_width_characters_take_no_room(tmp_path: Path, char: str) -> None:
    renderer = _renderer(tmp_path)
    metrics = renderer.tmp_native_glyph_metrics("font", tmp_path / "f.ttf", char, BASE)
    assert metrics.advance == 0.0
