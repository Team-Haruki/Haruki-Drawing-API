#!/usr/bin/env python3
# ruff: noqa
from __future__ import annotations

import argparse
import html
import json
import math
import re
import struct
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote

from src.core.path_safety import resolve_cli_path
from src.sekai.profile.custom_profile.tmp_markup import (
    TMP_ACCEPTED_TAG_NAMES,
    TMP_NAMED_COLORS,
    UNIT_FONT_UNITS,
    UNIT_PERCENTAGE,
    UNIT_PIXELS,
    VALUE_COLOR,
    VALUE_NONE,
    VALUE_NUMERIC,
    VALUE_STRING,
    TMPTag,
    convert_tmp_float,
    preprocess_tmp_text,
    tmp_hex_chars_to_color,
    tmp_attribute_parameters,
    tmp_hex_range_to_color,
    tokenize_tmp_tag,
)
from src.sekai.profile.custom_profile.tmp_sprites import (
    TMP_SPRITE_ASSET_RESOURCE_NAME,
    TMP_SPRITE_BY_NAME_HASH,
    TMP_SPRITE_BY_UNICODE,
    TMP_SPRITE_CHARACTERS,
    TMPSpriteRef,
    tmp_simple_hash,
)


DEFAULT_PROFILE = Path("/Users/deseer/PycharmProjects/metadata/profile.json")
DEFAULT_MASTERDATA = Path("/Users/deseer/PycharmProjects/haruki-sekai-sc-master/master")
DEFAULT_ASSETS = Path("/Users/deseer/PycharmProjects/Haruki-Drawing-API/data/cn-assets/startapp/custom_profile")
DEFAULT_FONTS = Path("/Users/deseer/Downloads/sekai-custom-profile-fonts/cn/fonts")

CANVAS_W = 2048
CANVAS_H = 1024
GAME_VIEWPORT_TOP = 58
GAME_VIEWPORT_H = 909
TMP_OUTLINE_FACTOR = 0.11
SHAPE_OUTLINE_SCALE_FACTOR = 0.055
TMP_SUPERSCRIPT_SIZE = 0.5
TMP_SUPERSCRIPT_OFFSET_FACTOR = 0.88
TMP_SUBSCRIPT_SIZE = 0.5
TMP_SUBSCRIPT_OFFSET_FACTOR = -0.12
TMP_FLOAT_PREFIX_RE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)")


@dataclass(frozen=True)
class TextStyle:
    color: str
    alpha: float
    size: float
    scale_x: float
    cspace: float
    mspace: float | None
    indent: float
    line_indent: float
    line_height: float | None
    rotate: float
    voffset: float
    mark_color: str | None
    bold: bool
    italic: bool
    underline: bool
    strike: bool
    indent_percent: float | None = None
    line_indent_percent: float | None = None
    pos: float | None = None
    pos_percent: float | None = None
    # Horizontal advance of a TMP <space> tag; only set on TMP_SPACE_SENTINEL runs.
    space_advance: float = 0.0
    # <line-height=N%>: N/100 of the font face line height at the current size.
    line_height_percent: float | None = None
    # TMP m_underlineColor / m_strikethroughColor ("#rrggbbaa") when the character was laid out;
    # None means the text colour. Only read while ``underline`` / ``strike`` is set.
    underline_color: str | None = None
    strike_color: str | None = None
    # <mark padding="l,r,t,b">: HighlightState padding in pixels (left, right, top, bottom).
    mark_padding: tuple[float, float, float, float] | None = None
    # m_lineJustification set by <align=...> ("left", "right", "center", "justified", "flush");
    # None keeps the text's own alignment (TextData.type).
    justify: str | None = None
    # m_marginLeft / m_marginRight from <margin>, <margin-left>, <margin-right> (None = 0).
    margin_left: "TMPMarginLength | None" = None
    margin_right: "TMPMarginLength | None" = None
    # m_width from <width=N> in pixels, or <width=N%> as a fraction of the margin width.
    text_width: float | None = None
    text_width_percent: float | None = None
    # A sprite element (EmojiOne): only set on TMP_SPRITE_SENTINEL runs.
    sprite: "TMPSpriteRef | None" = None
    # TMP's m_fontScaleMultiplier (<sup> / <sub>). ``size`` already includes it; sprites, which
    # TMP scales from m_currentFontSize alone, and the adjusted line ascender divide it back out.
    script_scale: float = 1.0
    # m_ItalicAngle from <i angle=N>; None is the font asset's italicStyle (plain <i>).
    italic_angle: int | None = None


@dataclass(frozen=True)
class TMPMarginLength:
    """A <margin> length as TMP_Text.ValidateHtmlTag computes it, resolved against the margin width.

    Pixel and em values are already clamped to zero or more. A percentage is
    ``(m_marginWidth - (m_width != -1 ? m_width : 0)) * value / 100``, with m_width as it stood when
    the tag was read (``width_px`` / ``width_percent``), clamped to zero or more after resolving.
    """

    value: float
    percent: bool = False
    width_px: float | None = None
    width_percent: float | None = None

    def resolve(self, margin_width: float) -> float:
        if not self.percent:
            return self.value
        width = tmp_text_width(self.width_px, self.width_percent, margin_width)
        resolved = (margin_width - (width if width is not None else 0.0)) * self.value
        return resolved if resolved >= 0.0 else 0.0


def tmp_text_width(width_px: float | None, width_percent: float | None, margin_width: float) -> float | None:
    """m_width: <width=N> pixels or N% of m_marginWidth; None when unset (TMP's -1 sentinel)."""

    if width_px is not None:
        width = width_px
    elif width_percent is not None:
        width = margin_width * width_percent
    else:
        return None
    return None if width == -1.0 else width


# A <space=N> tag moves the pen without adding a character. It is carried as a one-character run of
# this sentinel (U+0000 cannot reach layout: TMP truncates text at the first NUL).
TMP_SPACE_SENTINEL = "\x00"
# A <pos=N> tag sets the pen to N once (m_xAdvance = N); carried the same way, with the target in
# TextStyle.pos (pixels) or TextStyle.pos_percent (fraction of the margin width).
TMP_POS_SENTINEL = "\x01"
TMP_PEN_SENTINELS = frozenset({TMP_SPACE_SENTINEL, TMP_POS_SENTINEL})
# A sprite element (<sprite> tag or an EmojiOne code point): one character of this sentinel per
# sprite, with TextStyle.sprite naming it. TMP keeps a sprite as one visible character too.
TMP_SPRITE_SENTINEL = "\x02"


@dataclass(frozen=True)
class TextRun:
    text: str
    style: TextStyle


@dataclass(frozen=True)
class TextBreak:
    # The character that ended the line: LF, VT, U+2028 or U+2029 (TMP justifies a line that ends
    # in U+2028 / U+2029, which are not control characters, but not one that ends in LF / VT).
    char: str = "\n"


@dataclass(frozen=True)
class TextStyleMarker:
    style: TextStyle


TextToken = TextRun | TextBreak | TextStyleMarker
INVALID_TMP_TAG = object()


def load_json(path: Path) -> Any:
    safe_path = resolve_cli_path(path, must_exist=True)
    with safe_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_index(path: Path) -> dict[int, dict[str, Any]]:
    if not path.exists():
        return {}
    return {int(item["id"]): item for item in load_json(path) if int(item.get("id", 0)) > 0}


def file_uri(path: Path) -> str:
    return path.resolve().as_uri()


def css_url(path: Path) -> str:
    return "url('" + file_uri(path).replace("'", "%27") + "')"


def svg_href(path: Path) -> str:
    return file_uri(path)


def svg_escape(value: str) -> str:
    return html.escape(value, quote=True)


def strip_tmp_quotes(value: str) -> str:
    value = (value or "").strip()
    if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
        value = value[1:-1].strip()
    return value


def tmp_hex_to_int(hex_char: str) -> int:
    if "0" <= hex_char <= "9":
        return ord(hex_char) - ord("0")
    if "A" <= hex_char <= "F":
        return ord(hex_char) - ord("A") + 10
    if "a" <= hex_char <= "f":
        return ord(hex_char) - ord("a") + 10
    return 15


def tmp_hex_byte(high: str, low: str) -> int:
    return tmp_hex_to_int(high) * 16 + tmp_hex_to_int(low)


def tmp_hex_pair_to_float(high: str, low: str) -> float:
    return max(0.0, min(1.0, tmp_hex_byte(high, low) / 255.0))


def normalize_color_hex(value: str, *, allow_tmp_invalid: bool) -> str | None:
    raw = strip_tmp_quotes(value)
    if raw.startswith("#"):
        raw = raw[1:]
    raw = raw.strip()
    if not raw:
        return None
    if len(raw) not in {3, 4, 6, 8}:
        return None
    if not allow_tmp_invalid and not re.fullmatch(r"[0-9a-fA-F]+", raw):
        return None
    if len(raw) in {3, 4}:
        return "".join(f"{tmp_hex_to_int(ch):x}" * 2 for ch in raw[:3])
    return "".join(f"{tmp_hex_to_int(ch):x}" for ch in raw[:6])


def tmp_color_alpha(value: str) -> float | None:
    raw = strip_tmp_quotes(value)
    if raw.startswith("#"):
        raw = raw[1:]
    raw = raw.strip()
    if len(raw) == 4:
        return tmp_hex_pair_to_float(raw[3], raw[3])
    if len(raw) == 8:
        return tmp_hex_pair_to_float(raw[6], raw[7])
    return None


def is_tmp_hash_color(value: str) -> bool:
    raw = strip_tmp_quotes(value)
    if not raw.startswith("#"):
        return False
    raw = raw[1:].strip()
    return len(raw) in {3, 4, 6, 8} and not any(ch.isspace() for ch in raw)


def parse_relaxed_float(raw: str) -> float:
    try:
        return float(raw)
    except ValueError:
        match = TMP_FLOAT_PREFIX_RE.match(raw.strip())
        if match is None:
            raise
        return float(match.group(0))


def color_or(default: str, value: str | None) -> str:
    value = (value or "").strip()
    if not value:
        return default
    raw = strip_tmp_quotes(value)
    allow_tmp_invalid = raw.startswith("#")
    normalized = normalize_color_hex(raw, allow_tmp_invalid=allow_tmp_invalid)
    if normalized is not None:
        return "#" + normalized
    return default


def parse_hex_alpha(value: str) -> float:
    raw = strip_tmp_quotes(value)
    if raw.startswith("#"):
        raw = raw[1:]
    raw = raw.strip()
    if not raw:
        return 1.0
    if len(raw) == 1:
        return tmp_hex_pair_to_float(raw[0], raw[0])
    return tmp_hex_pair_to_float(raw[0], raw[1])


def parse_tmp_color_alpha(value: str, fallback: float) -> float:
    alpha = tmp_color_alpha(value)
    return fallback if alpha is None else alpha


def parse_float(value: str, fallback: float) -> float:
    try:
        raw = strip_tmp_quotes(value)
        return parse_relaxed_float(raw.rstrip("%"))
    except ValueError:
        return fallback


def parse_tmp_numeric(
    value: str, fallback: float, font_size: float | None = None, percent_base: float | None = None
) -> float:
    raw = strip_tmp_quotes(value)
    lower = raw.lower()
    try:
        if lower.endswith("em"):
            number = parse_relaxed_float(lower[:-2].strip())
            return number * (font_size if font_size is not None else fallback)
        if lower.endswith("px"):
            return parse_relaxed_float(lower[:-2].strip())
        if lower.endswith("%"):
            number = parse_relaxed_float(lower[:-1].strip())
            base = percent_base if percent_base is not None else (font_size if font_size is not None else fallback)
            return base * number / 100.0
        return parse_relaxed_float(raw)
    except ValueError:
        return fallback


def parse_tmp_percent(value: str) -> float | None:
    raw = strip_tmp_quotes(value)
    if not raw.endswith("%"):
        return None
    try:
        return parse_relaxed_float(raw[:-1].strip()) / 100.0
    except ValueError:
        return None


def parse_tmp_scale(value: str, fallback: float) -> float:
    raw = strip_tmp_quotes(value)
    if not raw:
        return fallback
    # TMP treats whitespace inside tags as attribute separators, so
    # <scale=3 4> behaves like <scale=3> with a stray ignored attribute.
    raw = re.split(r"[\s,]+", raw, maxsplit=1)[0]
    try:
        if raw.endswith("%"):
            return parse_relaxed_float(raw[:-1].strip()) / 100.0
        return parse_relaxed_float(raw)
    except ValueError:
        return fallback


def parse_tmp_position(value: str, fallback: float) -> tuple[float, float | None]:
    percent = parse_tmp_percent(value)
    if percent is not None:
        return 0.0, percent
    return parse_tmp_numeric(value, fallback), None


def parse_tmp_tag_value(raw: str) -> str:
    value = raw.split("=", 1)[1].strip()
    if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
        value = value[1:-1].strip()
    return value


def apply_tmp_color(value: str, style: TextStyle) -> TextStyle:
    return replace(
        style,
        color=color_or(style.color, value),
        alpha=parse_tmp_color_alpha(value, style.alpha),
    )


def apply_tmp_indent(value: str, style: TextStyle, *, line: bool) -> TextStyle:
    percent = parse_tmp_percent(value)
    if line:
        if percent is not None:
            return replace(style, line_indent=0.0, line_indent_percent=percent)
        return replace(
            style,
            line_indent=parse_tmp_numeric(value, style.line_indent, style.size, style.size),
            line_indent_percent=None,
        )
    if percent is not None:
        return replace(style, indent=0.0, indent_percent=percent)
    return replace(style, indent=parse_tmp_numeric(value, style.indent, style.size, style.size), indent_percent=None)


def apply_tmp_value_tag(name: str, value: str, style: TextStyle) -> TextStyle | object:
    if name == "color":
        return apply_tmp_color(value, style)
    if name == "alpha":
        return replace(style, alpha=parse_hex_alpha(value))
    if name == "size":
        return replace(style, size=parse_tmp_numeric(value, style.size, style.size, style.size))
    if name == "scale":
        return replace(style, scale_x=parse_tmp_scale(value, style.scale_x), rotate=0.0)
    if name == "cspace":
        return replace(style, cspace=parse_tmp_numeric(value, style.cspace, style.size, style.size))
    if name == "mspace":
        return replace(style, mspace=parse_tmp_numeric(value, style.size, style.size, style.size))
    if name == "indent":
        return apply_tmp_indent(value, style, line=False)
    if name == "line-indent":
        return apply_tmp_indent(value, style, line=True)
    if name == "line-height":
        return replace(style, line_height=parse_tmp_numeric(value, style.size, style.size, style.size))
    if name == "rotate":
        return replace(style, rotate=parse_float(value, style.rotate), scale_x=1.0)
    if name == "voffset":
        return replace(style, voffset=parse_tmp_numeric(value, style.voffset, style.size, style.size))
    if name == "pos":
        pos, percent = parse_tmp_position(value, style.pos or 0.0)
        return replace(style, pos=pos, pos_percent=percent)
    if name == "mark":
        return replace(style, mark_color=color_or(style.color, value))
    return INVALID_TMP_TAG


def apply_tmp_simple_tag(tag_l: str, style: TextStyle) -> TextStyle | object:
    if tag_l == "sup":
        return replace(
            style,
            voffset=style.voffset + style.size * TMP_SUPERSCRIPT_OFFSET_FACTOR,
            size=style.size * TMP_SUPERSCRIPT_SIZE,
            script_scale=style.script_scale * TMP_SUPERSCRIPT_SIZE,
        )
    if tag_l == "sub":
        return replace(
            style,
            voffset=style.voffset + style.size * TMP_SUBSCRIPT_OFFSET_FACTOR,
            size=style.size * TMP_SUBSCRIPT_SIZE,
            script_scale=style.script_scale * TMP_SUBSCRIPT_SIZE,
        )
    if tag_l == "b":
        return replace(style, bold=True)
    if tag_l == "i":
        return replace(style, italic=True)
    if tag_l == "u":
        return replace(style, underline=True)
    if tag_l == "s":
        return replace(style, strike=True)
    if tag_l in {"nobr", "noparse", "uppercase", "allcaps", "lowercase", "smallcaps"}:
        return style
    return INVALID_TMP_TAG


def apply_tmp_tag(tag: str, style: TextStyle) -> TextStyle | None | object:
    raw = tag.strip()
    tag_l = raw.lower()
    if tag_l.startswith("/"):
        return None
    if tag_l.startswith("#") and is_tmp_hash_color(raw):
        return apply_tmp_color(raw, style)
    name, separator, _ = tag_l.partition("=")
    if separator and name in {
        "align",
        "width",
        "margin",
        "margin-left",
        "margin-right",
        "link",
        "style",
        "font",
        "font-weight",
        "space",
    }:
        return style
    if separator:
        return apply_tmp_value_tag(name, parse_tmp_tag_value(raw), style)
    return apply_tmp_simple_tag(tag_l, style)


def tmp_tag_kind(tag: str) -> str | None:
    raw = tag.strip().rstrip("/")
    tag_l = raw.lower()
    if tag_l.startswith("/"):
        tag_l = tag_l[1:].strip()
    name = tag_l.split("=", 1)[0].strip()
    if name.startswith("#") and is_tmp_hash_color(name):
        return "color"
    if name in {
        "color",
        "alpha",
        "size",
        "scale",
        "cspace",
        "mspace",
        "indent",
        "line-indent",
        "line-height",
        "rotate",
        "voffset",
        "pos",
        "mark",
        "b",
        "i",
        "u",
        "s",
        "sup",
        "sub",
        "nobr",
        "noparse",
        "align",
        "width",
        "margin",
        "margin-left",
        "margin-right",
        "link",
        "style",
        "font",
        "font-weight",
        "space",
        "uppercase",
        "allcaps",
        "lowercase",
        "smallcaps",
    }:
        return name
    return None


def restore_tmp_tag_kind(style: TextStyle, previous: TextStyle, kind: str) -> TextStyle:
    if kind == "color":
        return replace(style, color=previous.color, alpha=previous.alpha)
    updates = {
        "alpha": {"alpha": previous.alpha},
        "size": {"size": previous.size / (previous.script_scale or 1.0) * style.script_scale},
        "scale": {"scale_x": 1.0, "rotate": 0.0},
        "cspace": {"cspace": 0.0},
        "mspace": {"mspace": None},
        "indent": {"indent": previous.indent, "indent_percent": previous.indent_percent},
        "line-indent": {"line_indent": 0.0, "line_indent_percent": None},
        "line-height": {"line_height": None, "line_height_percent": None},
        "rotate": {"scale_x": 1.0, "rotate": 0.0},
        "voffset": {"voffset": 0.0},
        "mark": {"mark_color": previous.mark_color, "mark_padding": previous.mark_padding},
        "b": {"bold": previous.bold},
        "i": {"italic": previous.italic, "italic_angle": previous.italic_angle},
        "u": {"underline": previous.underline},
        "s": {"strike": previous.strike},
        "pos": {"pos": previous.pos, "pos_percent": previous.pos_percent},
    }.get(kind)
    if updates is not None:
        return replace(style, **updates)
    if kind in {"sup", "sub"}:
        # </sup> / </sub>: m_fontScaleMultiplier /= script size, m_baselineOffset = stack.Pop().
        return replace(style, size=previous.size, voffset=previous.voffset, script_scale=previous.script_scale)
    if kind in {
        "nobr",
        "noparse",
        "align",
        "width",
        "margin",
        "margin-left",
        "margin-right",
        "link",
        "style",
        "font",
        "font-weight",
        "space",
        "uppercase",
        "allcaps",
        "lowercase",
        "smallcaps",
    }:
        return style
    return previous


def flush_tmp_text_buffer(runs: list[TextToken], buf: list[str], style: TextStyle) -> None:
    if not buf:
        return
    runs.append(TextRun("".join(buf), style))
    buf.clear()


# Fonts and materials the game can load through Resources "Fonts & Materials/<name>" (7.1.0 Resources
# container). <font>/<material> tags naming anything else are invalid in TMP and stay literal text.
TMP_GAME_RESOURCE_FONTS = frozenset({"fot-rodinntlgpro-db_live", "liberationsans sdf", "liberationsans sdf - fallback"})
TMP_GAME_RESOURCE_MATERIALS = TMP_GAME_RESOURCE_FONTS | frozenset(
    {
        "fot-rodinntlgpro-db_livepreset",
        "fot-rodinntlgpro-db_livepreview",
        "liberationsans sdf - drop shadow",
        "liberationsans sdf - outline",
    }
)
TMP_SMALLCAPS_SCALE = 0.8
TMP_LINE_BREAK_CHARS = frozenset({"\n", "\x0b", "\u2028", "\u2029"})
TMP_DEFAULT_HIGHLIGHT = (255, 255, 0, 64)


def _rgba_hex(rgba: tuple[int, int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}{:02x}".format(*rgba)


def _style_with_rgba(style: TextStyle, rgba: tuple[int, int, int, int]) -> TextStyle:
    r, g, b, a = rgba
    return replace(style, color=f"#{r:02x}{g:02x}{b:02x}", alpha=a / 255.0)


@dataclass
class _TMPParseState:
    base_style: TextStyle
    style: TextStyle
    runs: list[TextToken]
    buf: list[str]
    stacks: dict[str, list[TextStyle]]
    no_parsing: bool = False
    upper_case: int = 0
    lower_case: int = 0
    small_caps: int = 0
    # m_underlineColorStack / m_strikethroughColorStack (TMP_TextProcessingStack semantics).
    underline_colors: "_TMPColorStack | None" = None
    strike_colors: "_TMPColorStack | None" = None
    # m_lineJustificationStack (default = the text's own alignment, None here).
    justify_stack: "_TMPColorStack | None" = None
    # m_tintSprite: set by every <sprite> tag, kept for the unicode sprites that follow.
    sprite_tint: bool = False
    # m_fontStyleStack counts of Superscript / Subscript, and m_baselineOffsetStack, which
    # <sup> and <sub> share.
    script_counts: dict[str, int] = field(default_factory=dict)
    script_offsets: list[float] = field(default_factory=list)


class _TMPColorStack:
    """TMP_TextProcessingStack<Color32>: SetDefault / Add / Remove as TMP 3.0.6 uses them.

    Remove never drops below the default item, and returns the new current item.
    """

    def __init__(self, default: str | None, capacity: int | None = None) -> None:
        self.items = [default]
        self.index = 1
        # Stacks built over a fixed array (m_lineJustificationStack has 16 slots) ignore Add past it.
        self.capacity = capacity

    def add(self, item: str | None) -> None:
        if self.capacity is not None and self.index >= self.capacity:
            return
        del self.items[self.index :]
        self.items.append(item)
        self.index += 1

    def remove(self) -> str:
        self.index -= 1
        if self.index <= 0:
            self.index = 1
            return self.items[0]
        return self.items[self.index - 1]


def _html_rgba(style: TextStyle) -> tuple[int, int, int, int]:
    value = style.color.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))
    return r, g, b, max(0, min(255, round(style.alpha * 255)))


def _open_kind(state: _TMPParseState, kind: str, next_style: TextStyle) -> bool:
    if next_style != state.style:
        flush_tmp_text_buffer(state.runs, state.buf, state.style)
        state.runs.append(TextStyleMarker(next_style))
    state.stacks.setdefault(kind, []).append(state.style)
    state.style = next_style
    return True


def _close_kind(state: _TMPParseState, kind: str) -> bool:
    stack = state.stacks.get(kind)
    previous = stack.pop() if stack else state.base_style
    restored = restore_tmp_tag_kind(state.style, previous, kind)
    if restored != state.style:
        flush_tmp_text_buffer(state.runs, state.buf, state.style)
        state.runs.append(TextStyleMarker(restored))
    state.style = restored
    return True


def _decrement(value: int) -> int:
    return value - 1 if value > 0 else 0


def _length_value(tag: TMPTag, style: TextStyle, *, percent_ok: bool) -> float | None | object:
    """px / em(current size) value; INVALID_TMP_TAG for a rejected value or a disallowed percentage."""
    value = tag.number()
    if value is None:
        return INVALID_TMP_TAG
    if tag.unit == UNIT_FONT_UNITS:
        return value * style.size
    if tag.unit == UNIT_PERCENTAGE:
        return None if percent_ok else INVALID_TMP_TAG
    return value


def _apply_size(tag: TMPTag, state: _TMPParseState) -> bool:
    value = tag.number()
    if value is None:
        return False
    base = state.base_style.size
    if tag.unit == UNIT_PIXELS:
        size = base + value if tag.chars[5:6] in {"+", "-"} else value
    elif tag.unit == UNIT_FONT_UNITS:
        size = base * value
    else:
        size = base * value / 100.0
    # m_currentFontSize; the drawn size keeps m_fontScaleMultiplier (<sup> / <sub>).
    return _open_kind(state, "size", replace(state.style, size=size * state.style.script_scale))


def _apply_color(tag: TMPTag, state: _TMPParseState) -> bool:
    count = len(tag.chars)
    if tag.chars[6:7] == "#" and count in {10, 11, 13, 15}:
        rgba = tmp_hex_chars_to_color(tag.chars, count)
    else:
        rgba = TMP_NAMED_COLORS.get(tag.value()) if tag.attribute(0).value_type == VALUE_STRING else None
        if rgba is None:
            return False
    return _open_kind(state, "color", _style_with_rgba(state.style, rgba))


def _apply_mark(tag: TMPTag, state: _TMPParseState) -> bool:
    rgba = TMP_DEFAULT_HIGHLIGHT
    padding: tuple[float, float, float, float] | None = None
    for index, attr in enumerate(tag.attributes):
        if index > 0 and not attr.name:
            break
        name = attr.name
        if name in {"mark", "MARK"}:
            if attr.value_type == VALUE_COLOR:
                first = tag.attribute(0)
                rgba = tmp_hex_range_to_color(tag.chars, first.value_start, first.value_length)
        elif name in {"color", "COLOR"}:
            rgba = tmp_hex_range_to_color(tag.chars, attr.value_start, attr.value_length)
        elif name == "padding":
            params = tmp_attribute_parameters(tag.chars, attr.value_start, attr.value_length)
            if len(params) != 4:
                return False
            # TMP_Offset(left, right, top, bottom) * m_fontSize * 0.01
            padding = tuple(value * state.style.size * 0.01 for value in params)
    alpha = min(round(state.style.alpha * 255), rgba[3])
    return _open_kind(
        state,
        "mark",
        replace(state.style, mark_color=_rgba_hex((*rgba[:3], alpha)), mark_padding=padding),
    )


def _open_line_style(tag: TMPTag, state: _TMPParseState, key: str) -> bool:
    """<u> / <s>: the style flag plus m_underlineColor / m_strikethroughColor.

    The colour is the second attribute when it is named color/COLOR, its alpha capped by the
    current text alpha; otherwise the text colour at the tag.
    """
    html = _html_rgba(state.style)
    attr = tag.attribute(1)
    if attr.name in {"color", "COLOR"}:
        rgba = tmp_hex_range_to_color(tag.chars, attr.value_start, attr.value_length)
        color = _rgba_hex((*rgba[:3], min(html[3], rgba[3])))
    else:
        color = _rgba_hex(html)
    if key == "u":
        state.underline_colors.add(color)
        next_style = replace(state.style, underline=True, underline_color=color)
    else:
        state.strike_colors.add(color)
        next_style = replace(state.style, strike=True, strike_color=color)
    return _open_kind(state, key, next_style)


def _close_line_style(state: _TMPParseState, key: str) -> bool:
    _close_kind(state, key[1:])
    if key == "/u":
        # TMP 3.0.6 pops the underline colour stack twice for </u> (component style has no underline).
        state.underline_colors.remove()
        color = state.underline_colors.remove()
        next_style = replace(state.style, underline_color=color)
    else:
        color = state.strike_colors.remove()
        next_style = replace(state.style, strike_color=color)
    if next_style != state.style:
        flush_tmp_text_buffer(state.runs, state.buf, state.style)
        state.runs.append(TextStyleMarker(next_style))
        state.style = next_style
    return True


def _apply_space(tag: TMPTag, state: _TMPParseState) -> bool:
    value = _length_value(tag, state.style, percent_ok=False)
    if value is INVALID_TMP_TAG:
        return False
    if value:
        flush_tmp_text_buffer(state.runs, state.buf, state.style)
        state.runs.append(TextRun(TMP_SPACE_SENTINEL, replace(state.style, space_advance=float(value))))
    return True


def _apply_indent(tag: TMPTag, state: _TMPParseState, *, line: bool) -> bool:
    value = tag.number()
    if value is None:
        return False
    if tag.unit == UNIT_PERCENTAGE:
        if line:
            next_style = replace(state.style, line_indent=0.0, line_indent_percent=value / 100.0)
        else:
            next_style = replace(state.style, indent=0.0, indent_percent=value / 100.0)
    else:
        amount = value * state.style.size if tag.unit == UNIT_FONT_UNITS else value
        if line:
            next_style = replace(state.style, line_indent=amount, line_indent_percent=None)
        else:
            next_style = replace(state.style, indent=amount, indent_percent=None)
    _open_kind(state, "line-indent" if line else "indent", next_style)
    # The tags also move the pen where they stand: <indent> sets m_xAdvance = indent, <line-indent>
    # adds to it. Later lines start at indent + line-indent (StyledLine.start_style).
    if line:
        if tag.unit != UNIT_PERCENTAGE and next_style.line_indent:
            # (A percentage line-indent is not moved mid-line: its margin width is unknown here.)
            flush_tmp_text_buffer(state.runs, state.buf, state.style)
            state.runs.append(TextRun(TMP_SPACE_SENTINEL, replace(next_style, space_advance=next_style.line_indent)))
    else:
        if tag.unit == UNIT_PERCENTAGE:
            target = replace(next_style, pos=0.0, pos_percent=next_style.indent_percent)
        else:
            target = replace(next_style, pos=next_style.indent, pos_percent=None)
        flush_tmp_text_buffer(state.runs, state.buf, state.style)
        state.runs.append(TextRun(TMP_POS_SENTINEL, target))
    return True


def _apply_line_height(tag: TMPTag, state: _TMPParseState) -> bool:
    value = tag.number()
    if value is None:
        return False
    if tag.unit == UNIT_PERCENTAGE:
        next_style = replace(state.style, line_height=None, line_height_percent=value / 100.0)
    else:
        amount = value * state.style.size if tag.unit == UNIT_FONT_UNITS else value
        next_style = replace(state.style, line_height=amount, line_height_percent=None)
    return _open_kind(state, "line-height", next_style)


def _apply_pos(tag: TMPTag, state: _TMPParseState) -> bool:
    value = tag.number()
    if value is None:
        return False
    if tag.unit == UNIT_PERCENTAGE:
        target = replace(state.style, pos=0.0, pos_percent=value / 100.0)
    else:
        amount = value * state.style.size if tag.unit == UNIT_FONT_UNITS else value
        target = replace(state.style, pos=amount, pos_percent=None)
    flush_tmp_text_buffer(state.runs, state.buf, state.style)
    state.runs.append(TextRun(TMP_POS_SENTINEL, target))
    return True


def _open_script(state: _TMPParseState, kind: str) -> bool:
    """<sup> / <sub>: m_fontScaleMultiplier *= size, push m_baselineOffset, then raise / lower it."""

    state.script_offsets.append(state.style.voffset)
    state.script_counts[kind] = state.script_counts.get(kind, 0) + 1
    return _set_style(state, apply_tmp_simple_tag(kind, state.style))


def _close_script(state: _TMPParseState, kind: str) -> bool:
    """</sup> / </sub>: only while that style is on; pops the shared baseline-offset stack.

    A closing tag of the other kind (``<sup>a</sub>``) is consumed and changes nothing.
    """

    count = state.script_counts.get(kind, 0)
    if count <= 0:
        return True
    state.script_counts[kind] = count - 1
    style = state.style
    if style.script_scale < 1.0:
        factor = TMP_SUPERSCRIPT_SIZE if kind == "sup" else TMP_SUBSCRIPT_SIZE
        voffset = state.script_offsets.pop() if state.script_offsets else 0.0
        style = replace(style, size=style.size / factor, script_scale=style.script_scale / factor, voffset=voffset)
    return _set_style(state, style)


def _set_style(state: _TMPParseState, next_style: TextStyle) -> bool:
    if next_style != state.style:
        flush_tmp_text_buffer(state.runs, state.buf, state.style)
        state.runs.append(TextStyleMarker(next_style))
    state.style = next_style
    return True


def _apply_align(tag: TMPTag, state: _TMPParseState) -> bool:
    """<align=left|right|center|justified|flush>: m_lineJustification, pushed on its stack."""

    value = tag.value()
    if value not in _TMP_ALIGN_VALUES or tag.attribute(0).value_type != VALUE_STRING:
        return False
    state.justify_stack.add(value)
    return _set_style(state, replace(state.style, justify=value))


def _margin_length(value: float, unit: int, state: _TMPParseState) -> TMPMarginLength:
    style = state.style
    if unit == UNIT_PERCENTAGE:
        return TMPMarginLength(
            value / 100.0, percent=True, width_px=style.text_width, width_percent=style.text_width_percent
        )
    amount = value * style.size if unit == UNIT_FONT_UNITS else value
    return TMPMarginLength(amount if amount >= 0.0 else 0.0)


def _apply_margin(tag: TMPTag, state: _TMPParseState, key: str) -> bool:
    """<margin=N>, <margin left=N right=N>, <margin-left=N>, <margin-right=N> (px, em, %)."""

    style = state.style
    first = tag.attribute(0)
    if key != "margin" or first.value_type == VALUE_NUMERIC:
        value = tag.number()
        if value is None:
            return False
        length = _margin_length(value, tag.unit, state)
        if key == "margin-left":
            return _set_style(state, replace(style, margin_left=length))
        if key == "margin-right":
            return _set_style(state, replace(style, margin_right=length))
        return _set_style(state, replace(style, margin_left=length, margin_right=length))
    if first.value_type != VALUE_NONE:
        return False
    left, right = style.margin_left, style.margin_right
    for attr in tag.attributes[1:]:
        if not attr.name:
            break
        if attr.name not in {"left", "right"}:
            continue
        value = convert_tmp_float(tag.chars, attr.value_start, attr.value_length)
        if value is None:
            # TMP returns false here, but the margins already set by earlier attributes stay.
            _set_style(state, replace(style, margin_left=left, margin_right=right))
            return False
        length = _margin_length(value, attr.unit, state)
        if attr.name == "left":
            left = length
        else:
            right = length
    return _set_style(state, replace(style, margin_left=left, margin_right=right))


_TMP_ALIGN_VALUES = frozenset({"left", "right", "center", "justified", "flush"})
_TMP_CONSUMED_TAGS = frozenset(
    {
        "/a",
        "page",
        "nobr",
        "/nobr",
        "link",
        "/link",
        "action",
        "/action",
        "/font",
        "/material",
        "/gradient",
        "/font-weight",
        "/table",
        "tr",
        "/tr",
        "th",
        "/th",
        "/pos",
    }
)
_TMP_STYLE_TAGS = {
    "b": "bold",
    "u": "underline",
    "s": "strike",
}


def apply_tmp_markup(tag: TMPTag, state: _TMPParseState) -> bool:
    """ValidateHtmlTag's dispatch. Returns False when TMP rejects the tag (it is then shown as text)."""
    name = tag.name
    if state.no_parsing:
        if name in {"/noparse", "/NOPARSE"}:
            state.no_parsing = False
            return True
        return False
    if name in {"/noparse", "/NOPARSE"}:
        state.no_parsing = False
        return True
    chars = tag.chars
    if chars[:1] == "#":
        if len(chars) in {4, 5, 7, 9}:
            return _open_kind(state, "color", _style_with_rgba(state.style, tmp_hex_chars_to_color(chars, len(chars))))
        return False
    if name not in TMP_ACCEPTED_TAG_NAMES:
        return False
    key = name.lower()
    style = state.style
    if key in _TMP_CONSUMED_TAGS:
        return True
    if key in {"u", "s"}:
        return _open_line_style(tag, state, key)
    if key in {"/u", "/s"}:
        return _close_line_style(state, key)
    if key in _TMP_STYLE_TAGS:
        return _open_kind(state, key, replace(style, **{_TMP_STYLE_TAGS[key]: True}))
    if key == "i":
        angle_attr = tag.attribute(1)
        italic_angle = None
        if angle_attr.name in {"angle", "ANGLE"}:
            angle = convert_tmp_float(chars, angle_attr.value_start, angle_attr.value_length)
            if angle is None or not -180 <= int(angle) <= 180:
                return False
            italic_angle = int(angle)
        return _open_kind(state, "i", replace(style, italic=True, italic_angle=italic_angle))
    if key in {
        "/b",
        "/i",
        "/mark",
        "/color",
        "/size",
        "/indent",
        "/line-indent",
        "/line-height",
        "/voffset",
        "/scale",
        "/rotate",
        "/cspace",
        "/mspace",
    }:
        return _close_kind(state, key[1:])
    if key == "mark":
        return _apply_mark(tag, state)
    if key in {"sup", "sub"}:
        return _open_script(state, key)
    if key in {"/sup", "/sub"}:
        return _close_script(state, key[1:])
    if key == "font-weight":
        return tag.number() is not None
    if key == "voffset":
        value = _length_value(tag, style, percent_ok=False)
        if value is INVALID_TMP_TAG:
            return False
        return _open_kind(state, "voffset", replace(style, voffset=float(value)))
    if key == "pos":
        return _apply_pos(tag, state)
    if key == "size":
        return _apply_size(tag, state)
    if key == "font":
        value = tag.value()
        if value in {"default", "Default"}:
            return True
        material = tag.attribute(1)
        if material.name and material.name not in {"material", "MATERIAL"}:
            return False
        if material.name and tag.value(1).lower() not in TMP_GAME_RESOURCE_MATERIALS:
            return False
        return value.lower() in TMP_GAME_RESOURCE_FONTS
    if key == "material":
        value = tag.value()
        return value in {"default", "Default"} or value.lower() in TMP_GAME_RESOURCE_MATERIALS
    if key == "space":
        return _apply_space(tag, state)
    if key == "alpha":
        if tag.attribute(0).value_length != 3:
            return False
        alpha = tmp_hex_to_int(chars[7:8] or "f") * 16 + tmp_hex_to_int(chars[8:9] or "f")
        next_style = replace(style, alpha=alpha / 255.0)
        if next_style != style:
            flush_tmp_text_buffer(state.runs, state.buf, style)
            state.runs.append(TextStyleMarker(next_style))
        state.style = next_style
        return True
    if key == "align":
        return _apply_align(tag, state)
    if key == "/align":
        return _set_style(state, replace(style, justify=state.justify_stack.remove()))
    if key == "width":
        value = tag.number()
        if value is None or tag.unit == UNIT_FONT_UNITS:
            return False
        if tag.unit == UNIT_PERCENTAGE:
            return _set_style(state, replace(style, text_width=None, text_width_percent=value / 100.0))
        return _set_style(state, replace(style, text_width=value, text_width_percent=None))
    if key == "/width":
        return _set_style(state, replace(style, text_width=None, text_width_percent=None))
    if key == "/margin":
        return _set_style(state, replace(style, margin_left=None, margin_right=None))
    if key == "color":
        return _apply_color(tag, state)
    if key == "gradient":
        return False  # the game ships no Resources/Color Gradient Presets
    if key in {"cspace", "mspace"}:
        value = _length_value(tag, style, percent_ok=False)
        if value is INVALID_TMP_TAG:
            return False
        field_name = "cspace" if key == "cspace" else "mspace"
        return _open_kind(state, key, replace(style, **{field_name: float(value)}))
    if key in {"indent", "line-indent"}:
        return _apply_indent(tag, state, line=key == "line-indent")
    if key == "sprite":
        return _apply_sprite(tag, state)
    if key in {"lowercase", "uppercase", "allcaps", "smallcaps"}:
        if key == "lowercase":
            state.lower_case += 1
        elif key == "smallcaps":
            state.small_caps += 1
        else:
            state.upper_case += 1
        return True
    if key in {"/lowercase", "/uppercase", "/allcaps", "/smallcaps"}:
        if key == "/lowercase":
            state.lower_case = _decrement(state.lower_case)
        elif key == "/smallcaps":
            state.small_caps = _decrement(state.small_caps)
        else:
            state.upper_case = _decrement(state.upper_case)
        return True
    if key in {"margin", "margin-left", "margin-right"}:
        return _apply_margin(tag, state, key)
    if key == "line-height":
        return _apply_line_height(tag, state)
    if key == "noparse":
        state.no_parsing = True
        return True
    if key == "scale":
        value = tag.number()
        if value is None:
            return False
        return _open_kind(state, "scale", replace(style, scale_x=value, rotate=0.0))
    if key == "rotate":
        value = tag.number()
        if value is None:
            return False
        return _open_kind(state, "rotate", replace(style, rotate=value, scale_x=1.0))
    # <table>, <td>, </td> and <class> are recognised by TMP but rejected.
    return False


def _append_sprite(state: _TMPParseState, sprite: TMPSpriteRef) -> None:
    flush_tmp_text_buffer(state.runs, state.buf, state.style)
    state.runs.append(TextRun(TMP_SPRITE_SENTINEL, replace(state.style, sprite=sprite)))


def _apply_sprite(tag: TMPTag, state: _TMPParseState) -> bool:
    """TMP_Text.ValidateHtmlTag <sprite...> against the default sprite asset (EmojiOne).

    <sprite=N>, <sprite name="..">, <sprite index=N>, <sprite="EmojiOne" ...> plus tint / color / anim.
    A rejected tag stays literal text.
    """

    first = tag.attribute(0)
    sprite_index = -1
    if first.value_type not in {VALUE_NONE, VALUE_NUMERIC}:
        # A named sprite asset: Resources.Load("Sprite Assets/" + name), case-insensitive in Unity;
        # the client ships only Sprite Assets/EmojiOne. (A colour value lands here as well and fails.)
        if tag.value().lower() != TMP_SPRITE_ASSET_RESOURCE_NAME:
            return False
    count = len(TMP_SPRITE_CHARACTERS)
    if first.value_type == VALUE_NUMERIC:
        value = tag.number()
        if value is None:
            return False
        index = int(value)
        if index > count - 1:
            return False
        sprite_index = index
    color = (255, 255, 255, 255)
    # m_tintSprite is reset here and set by the attributes; a tag rejected further on keeps it.
    state.sprite_tint = False
    for position, attr in enumerate(tag.attributes):
        if position > 0 and not attr.name:
            break
        name = attr.name
        if name in {"name", "NAME"}:
            # valueHashCode exists for string values only; a numeric value hashes to 0.
            value_hash = tmp_simple_hash(tag.value(position)) if attr.value_type == VALUE_STRING else 0
            found = TMP_SPRITE_BY_NAME_HASH.get(value_hash, -1)
            if found == -1:
                return False
            sprite_index = found
        elif name in {"index", "INDEX"}:
            # TMP reads m_xmlAttribute[1] here whatever the attribute's own position.
            value = tag.number(1)
            if value is None:
                return False
            index = int(value)
            if index > count - 1:
                return False
            sprite_index = index
        elif name in {"tint", "TINT"}:
            value = tag.number(position)
            state.sprite_tint = (-32768.0 if value is None else value) != 0
        elif name in {"color", "COLOR"}:
            color = tmp_hex_range_to_color(tag.chars, attr.value_start, attr.value_length)
        elif name in {"anim", "ANIM"}:
            params = tmp_attribute_parameters(tag.chars, attr.value_start, attr.value_length)
            if len(params) != 3:
                return False
            # A still image shows the animation's first frame.
            sprite_index = int(params[0])
        elif name not in {"sprite", "SPRITE"}:
            return False
    if sprite_index == -1:
        return False
    if not 0 <= sprite_index < count:
        # TMP indexes the sprite table with it and throws; nothing sensible is drawn.
        return False
    _append_sprite(state, TMPSpriteRef(sprite_index, color, state.sprite_tint))
    return True


def _emit_tmp_char(state: _TMPParseState, char: str) -> None:
    sprite_index = TMP_SPRITE_BY_UNICODE.get(ord(char)) if len(char) == 1 else None
    if sprite_index is not None:
        # No custom-profile font (or fallback) maps these; TMP_Text.GetTextElement falls through to
        # the default sprite asset. GenerateTextMesh resets m_spriteColor to white for them.
        _append_sprite(state, TMPSpriteRef(sprite_index, (255, 255, 255, 255), state.sprite_tint))
        return
    single = len(char) == 1 and ord(char) <= 0xFFFF
    if state.upper_case:
        if single and char.islower() and len(char.upper()) == 1:
            char = char.upper()
    elif state.lower_case:
        if single and char.isupper() and len(char.lower()) == 1:
            char = char.lower()
    elif state.small_caps and single and char.islower() and len(char.upper()) == 1:
        flush_tmp_text_buffer(state.runs, state.buf, state.style)
        state.runs.append(TextRun(char.upper(), replace(state.style, size=state.style.size * TMP_SMALLCAPS_SCALE)))
        return
    state.buf.append(char)


def parse_tmp_text(value: str, base_style: TextStyle) -> list[TextToken]:
    """Tokenise custom-profile text the way TMP 3.0.6 does for a rich-text TextString source."""
    # A CR stays a character (TMP moves the pen back to the indent there); CRLF is not folded.
    text = preprocess_tmp_text(value)
    state = _TMPParseState(base_style=base_style, style=base_style, runs=[], buf=[], stacks={})
    state.underline_colors = _TMPColorStack(_rgba_hex(_html_rgba(base_style)))
    state.strike_colors = _TMPColorStack(_rgba_hex(_html_rgba(base_style)))
    state.justify_stack = _TMPColorStack(None, capacity=16)
    i = 0
    while i < len(text):
        char = text[i]
        if char == "<":
            tag = tokenize_tmp_tag(text, i + 1)
            if tag is not None and apply_tmp_markup(tag, state):
                i = tag.end + 1
                continue
        if char in TMP_LINE_BREAK_CHARS:
            # LF, VT, U+2028 and U+2029 end a line in TMP; a lone CR does not.
            flush_tmp_text_buffer(state.runs, state.buf, state.style)
            state.runs.append(TextBreak(char))
        else:
            _emit_tmp_char(state, char)
        i += 1
    flush_tmp_text_buffer(state.runs, state.buf, state.style)
    # TMP draws characters of a zero font size with no extent and no advance; a negative size
    # (relative <size=-N> past zero) is dropped the same way. <space> still advances in pixels.
    return [
        run
        for run in state.runs
        if isinstance(run, TextBreak)
        or (isinstance(run, TextStyleMarker) and run.style.size > 0)
        or (isinstance(run, TextRun) and run.text and (run.style.size > 0 or run.text in TMP_PEN_SENTINELS))
    ]


def split_runs_by_line(runs: list[TextToken]) -> list[list[TextRun]]:
    lines: list[list[TextRun]] = [[]]
    for run in runs:
        if isinstance(run, TextBreak):
            lines.append([])
            continue
        if isinstance(run, TextStyleMarker):
            continue
        parts = run.text.split("\n")
        for idx, part in enumerate(parts):
            if idx:
                lines.append([])
            if part:
                lines[-1].append(TextRun(part, run.style))
    return lines


def png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as f:
        header = f.read(24)
    if header[:8] != b"\x89PNG\r\n\x1a\n":
        return (1024, 1024)
    return struct.unpack(">II", header[16:24])


def unity_point(position: dict[str, Any]) -> tuple[float, float]:
    return CANVAS_W / 2 + float(position.get("x", 0)), CANVAS_H / 2 - float(position.get("y", 0))


def unity_rotation_degrees(rotation: dict[str, Any]) -> float:
    z = float(rotation.get("z", 0))
    w = float(rotation.get("w", 1))
    if z == 0 and w == 0:
        return 0.0
    return -math.degrees(2 * math.atan2(z, w))


def transform_attr(object_data: dict[str, Any], extra_scale_x: float = 1.0) -> str:
    x, y = unity_point(object_data.get("position", {}))
    scale = object_data.get("scale", {})
    sx = float(scale.get("x") or 1.0) * extra_scale_x
    sy = float(scale.get("y") or sx or 1.0)
    angle = unity_rotation_degrees(object_data.get("rotation", {}))
    return f"translate({x:.3f} {y:.3f}) rotate({angle:.5f}) scale({sx:.6f} {sy:.6f})"


def tmp_anchor(tmp_type: int) -> str:
    horizontal = tmp_type & 0x00F
    if horizontal == 0x02:
        return "middle"
    if horizontal == 0x04:
        return "end"
    return "start"


def font_path(font_dir: Path, font_name: str) -> Path | None:
    for suffix in (".otf", ".ttf", "-alt.otf"):
        candidate = font_dir / (font_name + suffix)
        if candidate.exists():
            return candidate
    return None


class Renderer:
    def __init__(
        self,
        masterdata: Path,
        assets: Path,
        fonts: Path,
        debug: bool = False,
        text_anchor_mode: str = "tmp",
        tmp_scale_mode: str = "x",
    ):
        self.masterdata = masterdata
        self.assets = assets
        self.fonts = fonts
        self.debug = debug
        self.text_anchor_mode = text_anchor_mode
        self.tmp_scale_mode = tmp_scale_mode
        self.colors = {
            item_id: color_or("#444466", item.get("colorCode"))
            for item_id, item in load_index(masterdata / "customProfileTextColors.json").items()
        }
        self.text_fonts = {
            item_id: str(item.get("fontName", "")).strip()
            for item_id, item in load_index(masterdata / "customProfileTextFonts.json").items()
        }
        self.shapes = load_index(masterdata / "customProfileShapeResources.json")
        self.general_bgs = load_index(masterdata / "customProfileGeneralBackgroundResources.json")
        self.story_bgs = load_index(masterdata / "customProfileStoryBackgroundResources.json")
        self.collections = load_index(masterdata / "customProfileCollectionResources.json")
        self.others = load_index(masterdata / "customProfileEtcResources.json")
        self.character_icons = load_index(masterdata / "customProfileCharacterIconResources.json")
        self.materials = load_index(masterdata / "customProfileMaterialResources.json")
        self.user_interface_icons = load_index(masterdata / "customProfileUserInterfaceIconResources.json")
        self.defined_masks = 0
        self.defs: list[str] = []

    def font_css(self) -> str:
        lines = [
            "text { white-space: pre; }",
            ".debug-axis { stroke: #ff00aa; stroke-width: 1; opacity: .35; }",
        ]
        for font_name in sorted(set(self.text_fonts.values())):
            if not font_name:
                continue
            path = font_path(self.fonts, font_name)
            if path:
                lines.append(f"@font-face {{ font-family: '{font_name}'; src: {css_url(path)}; font-weight: normal; }}")
        return "<style>\n" + "\n".join(lines) + "\n</style>"

    def resource_path(self, resource: dict[str, Any], fallback_dir: str | None = None) -> Path | None:
        load_val = str(resource.get("resourceLoadVal", "")).strip("/")
        file_name = str(resource.get("fileName", "")).strip("/")
        if not file_name:
            return None
        if not file_name.lower().endswith(".png"):
            file_name += ".png"
        if load_val.startswith("custom_profile/"):
            rel = load_val.removeprefix("custom_profile/")
        elif load_val == "custom_profile":
            rel = ""
        elif fallback_dir:
            rel = fallback_dir
        else:
            rel = load_val
        path = self.assets / rel / file_name
        return path if path.exists() else None

    def mask_for_image(self, path: Path, width: int, height: int) -> str:
        self.defined_masks += 1
        mask_id = f"mask_{self.defined_masks}"
        self.defs.append(
            f'<mask id="{mask_id}" maskUnits="userSpaceOnUse" '
            f'x="{-width / 2:.3f}" y="{-height / 2:.3f}" width="{width}" height="{height}">'
            f'<image href="{svg_href(path)}" x="{-width / 2:.3f}" y="{-height / 2:.3f}" '
            f'width="{width}" height="{height}" />'
            "</mask>"
        )
        return mask_id

    def render_image(self, element_type: str, item: dict[str, Any], resource: dict[str, Any]) -> str:
        if not item.get("objectData", {}).get("visible", False):
            return ""
        path = self.resource_path(resource)
        if not path:
            return self.render_placeholder(element_type, item)
        w, h = png_size(path)
        transform = transform_attr(item["objectData"])
        return (
            f'<g transform="{transform}">'
            f'<image href="{svg_href(path)}" x="{-w / 2:.3f}" y="{-h / 2:.3f}" '
            f'width="{w}" height="{h}" />'
            "</g>"
        )

    def render_shape(self, item: dict[str, Any]) -> str:
        if not item.get("objectData", {}).get("visible", False):
            return ""
        resource = self.shapes.get(int(item.get("id", 0)), {})
        path = self.resource_path(resource, "shape")
        if not path:
            return self.render_placeholder("shape", item)

        w, h = png_size(path)
        mask_id = self.mask_for_image(path, w, h)
        transform = transform_attr(item["objectData"])
        fill = self.colors.get(int(item.get("colorId", 0)), "#ffffff")
        outline = self.colors.get(int(item.get("outlineColorId", 0)), fill)
        alpha = max(0.0, min(1.0, float(item.get("alpha", 1.0))))
        outline_alpha = max(0.0, min(1.0, float(item.get("outlineAlpha", 0.0))))
        outline_size = max(0.0, float(item.get("outlineSize", 0.0)))
        outline_scale = 1.0 + outline_size * SHAPE_OUTLINE_SCALE_FACTOR

        parts = [f'<g transform="{transform}">']
        if outline_alpha > 0 and outline_size > 0:
            parts.append(
                f'<g transform="scale({outline_scale:.5f})" opacity="{outline_alpha:.4f}">'
                f'<rect x="{-w / 2:.3f}" y="{-h / 2:.3f}" width="{w}" height="{h}" '
                f'fill="{outline}" mask="url(#{mask_id})" />'
                "</g>"
            )
        if alpha > 0:
            parts.append(
                f'<rect x="{-w / 2:.3f}" y="{-h / 2:.3f}" width="{w}" height="{h}" '
                f'fill="{fill}" opacity="{alpha:.4f}" mask="url(#{mask_id})" />'
            )
        parts.append("</g>")
        return "".join(parts)

    def svg_base_text_style(self, color: str, size: float) -> TextStyle:
        return TextStyle(
            color=color,
            alpha=1.0,
            size=size,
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

    def svg_text_line_size(self, line: list[TextRun], base_size: float) -> float:
        return max(
            ((run.style.line_height if run.style.line_height is not None else run.style.size) for run in line),
            default=base_size,
        )

    def svg_text_run_transform(self, style: TextStyle, x: float, y: float) -> tuple[float, str]:
        if self.tmp_scale_mode == "uniform":
            return style.size * style.scale_x, ""
        if math.isclose(style.scale_x, 1.0, abs_tol=1.0e-9):
            return style.size, ""
        return (
            style.size,
            f" translate({x:.3f} {y:.3f}) scale({style.scale_x:.6f} 1) translate({-x:.3f} {-y:.3f})",
        )

    def render_svg_text_run(
        self,
        run: TextRun,
        font_name: str,
        outline_color: str,
        outline_size: float,
        anchor: str,
        x_cursor: float,
        baseline: float,
    ) -> tuple[str, float]:
        style = run.style
        y = baseline - style.voffset
        effective_size, scale_transform = self.svg_text_run_transform(style, x_cursor, y)
        stroke = (
            f' stroke="{outline_color}" stroke-width="{outline_size:.3f}" '
            'paint-order="stroke fill" stroke-linejoin="round"'
            if outline_size > 0
            else ""
        )
        rotate_attr = f" rotate({-style.rotate:.5f} {x_cursor:.3f} {y:.3f})" if style.rotate else ""
        transform_bits = (scale_transform + rotate_attr).strip()
        transform_attr_text = f' transform="{transform_bits}"' if transform_bits else ""
        decorations = [
            name for enabled, name in ((style.underline, "underline"), (style.strike, "line-through")) if enabled
        ]
        decoration_attr = f' text-decoration="{" ".join(decorations)}"' if decorations else ""
        font_weight = ' font-weight="700"' if style.bold else ""
        font_style = ' font-style="italic"' if style.italic else ""
        anchor_attr = "middle" if self.text_anchor_mode == "center" else anchor
        svg = (
            f'<text x="{x_cursor:.3f}" y="{y:.3f}" text-anchor="{anchor_attr}" '
            f'dominant-baseline="central" font-family="{svg_escape(font_name)}, sans-serif" '
            f'font-size="{effective_size:.3f}" fill="{style.color}" fill-opacity="{style.alpha:.4f}"'
            f"{font_weight}{font_style}{decoration_attr}{stroke}{transform_attr_text}>{svg_escape(run.text)}</text>"
        )
        advance = style.mspace if style.mspace is not None else effective_size * 0.55 * style.scale_x
        return svg, x_cursor + len(run.text) * (advance + style.cspace)

    def render_svg_text_line(
        self,
        line: list[TextRun],
        y: float,
        base_size: float,
        line_spacing: float,
        font_name: str,
        outline_color: str,
        outline_size: float,
        anchor: str,
    ) -> tuple[list[str], float]:
        line_size = self.svg_text_line_size(line, base_size)
        baseline = y + line_size / 2
        x_cursor = 0.0
        parts: list[str] = []
        for run in line:
            svg, x_cursor = self.render_svg_text_run(
                run,
                font_name,
                outline_color,
                outline_size,
                anchor,
                x_cursor,
                baseline,
            )
            parts.append(svg)
        return parts, y + line_size * (1.0 + line_spacing)

    def render_text(self, item: dict[str, Any]) -> str:
        if not item.get("objectData", {}).get("visible", False):
            return ""
        raw_text = str(item.get("text", ""))
        if not raw_text.strip():
            return ""
        font_id = int(item.get("fontId", 0))
        font_name = self.text_fonts.get(font_id, "sans-serif") or "sans-serif"
        base_color = self.colors.get(int(item.get("colorId", 0)), "#444466")
        base_size = float(item.get("size", 24.0))
        outline_color = self.colors.get(int(item.get("outlineColorId", 0)), base_color)
        outline_size = max(0.0, float(item.get("outlineSize", 0.0))) * base_size * TMP_OUTLINE_FACTOR
        line_spacing = float(item.get("lineSpacing", 0.0))
        anchor = tmp_anchor(int(item.get("type", 513)))
        runs = parse_tmp_text(raw_text, self.svg_base_text_style(base_color, base_size))
        lines = split_runs_by_line(runs)
        transform = transform_attr(item["objectData"])
        parts = [f'<g transform="{transform}">']
        total_height = sum(self.svg_text_line_size(line, base_size) * (1.0 + line_spacing) for line in lines)
        y = -total_height / 2
        for line in lines:
            line_parts, y = self.render_svg_text_line(
                line,
                y,
                base_size,
                line_spacing,
                font_name,
                outline_color,
                outline_size,
                anchor,
            )
            parts.extend(line_parts)
        parts.append("</g>")
        return "".join(parts)

    def render_placeholder(self, element_type: str, item: dict[str, Any]) -> str:
        if not item.get("objectData", {}).get("visible", False):
            return ""
        transform = transform_attr(item["objectData"])
        label = svg_escape(f"{element_type}:{item.get('id', '?')}")
        return (
            f'<g transform="{transform}" opacity=".55">'
            '<rect x="-80" y="-24" width="160" height="48" rx="8" fill="#ffffff" stroke="#ff6688" />'
            f'<text text-anchor="middle" dominant-baseline="central" font-size="18" fill="#ff3366">{label}</text>'
            "</g>"
        )

    def render_layout(self, card: dict[str, Any]) -> str:
        layout = card["customProfileCard"]
        elements: list[tuple[int, str]] = []

        def add(layer_item: dict[str, Any], svg: str) -> None:
            if svg:
                elements.append((int(layer_item.get("objectData", {}).get("layer", 0)), svg))

        for item in layout.get("generalBackgrounds", []):
            add(item, self.render_image("general_background", item, self.general_bgs.get(int(item.get("id", 0)), {})))
        for item in layout.get("storyBackgrounds", []):
            add(item, self.render_image("story_background", item, self.story_bgs.get(int(item.get("id", 0)), {})))
        for item in layout.get("shapes", []):
            add(item, self.render_shape(item))
        for item in layout.get("texts", []):
            add(item, self.render_text(item))
        for item in layout.get("collections", []):
            add(item, self.render_image("collection", item, self.collections.get(int(item.get("id", 0)), {})))
        for item in layout.get("others", []):
            add(item, self.render_image("other", item, self.others.get(int(item.get("id", 0)), {})))
        for item in layout.get("characterIcons", []):
            add(
                item,
                self.render_image("character_icon", item, self.character_icons.get(int(item.get("id", 0)), {})),
            )
        for item in layout.get("materials", []):
            add(item, self.render_image("material", item, self.materials.get(int(item.get("id", 0)), {})))
        for item in layout.get("userInterfaceIcons", []):
            add(
                item,
                self.render_image(
                    "user_interface_icon", item, self.user_interface_icons.get(int(item.get("id", 0)), {})
                ),
            )
        elements.sort(key=lambda pair: pair[0])

        debug = ""
        if self.debug:
            debug = (
                '<line class="debug-axis" x1="0" y1="512" x2="2048" y2="512" />'
                '<line class="debug-axis" x1="1024" y1="0" x2="1024" y2="1024" />'
            )
        defs = "<defs>" + self.font_css() + "".join(self.defs) + "</defs>"
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{CANVAS_W}" height="{CANVAS_H}" '
            f'viewBox="0 0 {CANVAS_W} {CANVAS_H}">'
            f"{defs}"
            '<rect width="2048" height="1024" fill="#ffffff" />'
            f"{debug}" + "".join(svg for _, svg in elements) + "</svg>\n"
        )


def select_cards(
    profile: dict[str, Any], seq: int | None, card_id: int | None, all_cards: bool
) -> list[dict[str, Any]]:
    cards = list(profile.get("userCustomProfileCards", []))
    if all_cards:
        return sorted(cards, key=lambda c: int(c.get("seq", 0)))
    if card_id is not None:
        return [c for c in cards if int(c.get("customProfileCardId", 0)) == card_id]
    target_seq = seq or 1
    return [c for c in cards if int(c.get("seq", 0)) == target_seq]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--masterdata", type=Path, default=DEFAULT_MASTERDATA)
    parser.add_argument("--assets", type=Path, default=DEFAULT_ASSETS)
    parser.add_argument("--fonts", type=Path, default=DEFAULT_FONTS)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out")
    parser.add_argument("--seq", type=int)
    parser.add_argument("--card-id", type=int)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--text-anchor-mode", choices=["tmp", "center"], default="tmp")
    parser.add_argument("--tmp-scale-mode", choices=["x", "uniform"], default="x")
    args = parser.parse_args()

    output_dir = resolve_cli_path(args.out)
    output_dir.mkdir(parents=True, exist_ok=True)
    profile = load_json(args.profile)
    cards = select_cards(profile, args.seq, args.card_id, args.all)
    if not cards:
        raise SystemExit("no matching custom profile card")
    for card in cards:
        renderer = Renderer(
            args.masterdata,
            args.assets,
            args.fonts,
            debug=args.debug,
            text_anchor_mode=args.text_anchor_mode,
            tmp_scale_mode=args.tmp_scale_mode,
        )
        svg = renderer.render_layout(card)
        seq = int(card.get("seq", 0))
        cid = int(card.get("customProfileCardId", 0))
        path = output_dir / f"custom_profile_seq{seq:02d}_card{cid:02d}.svg"
        path.write_text(svg, encoding="utf-8")
        print(path)


if __name__ == "__main__":
    main()
