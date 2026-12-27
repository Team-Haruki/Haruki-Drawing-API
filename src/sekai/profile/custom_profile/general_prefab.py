"""Shared display lists for the small custom-profile ``GeneralContentView`` prefabs.

The Unity prefab JSON remains the source of the constants below.  This module turns the
profile values into a renderer-neutral list of sprite and text operations. The Pillow
adapter and the native emitter replay the same list without duplicating layout.

Text fitting and wrapping depend on the selected font, so the pure builder accepts a metrics
protocol. The native metrics provider and the separate Pillow adapter implement that
protocol without changing prefab geometry.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import math
from pathlib import Path
from typing import Any, Literal, Protocol, TypeAlias

Color = tuple[int, int, int, int]
Tint = tuple[float, float, float, float] | Color
Rect = tuple[float, float, float, float]
Sampling = Literal["nearest", "bilinear", "bicubic", "lanczos"]
ImageFit = Literal["stretch", "cover"]
ResourcePolicy = Literal["required", "optional", "fallback"]
AssetPath = str | Path

CHARA_LIST: tuple[tuple[str | None, int | None], ...] = (
    ("miku", 21),
    ("rin", 22),
    ("len", 23),
    ("luka", 24),
    ("meiko", 25),
    ("kaito", 26),
    (None, None),
    (None, None),
    ("ick", 1),
    ("saki", 2),
    ("hnm", 3),
    ("shiho", 4),
    ("mnr", 5),
    ("hrk", 6),
    ("airi", 7),
    ("szk", 8),
    ("khn", 9),
    ("an", 10),
    ("akt", 11),
    ("toya", 12),
    ("tks", 13),
    ("emu", 14),
    ("nene", 15),
    ("rui", 16),
    ("knd", 17),
    ("mfy", 18),
    ("ena", 19),
    ("mzk", 20),
)
CHARACTER_RANK_CELL_SIZE = (196.0, 85.0)
CHARACTER_RANK_CELL_CENTER_X = (137.5, 348.5, 559.5, 770.5)
CHARACTER_RANK_ROW_STEP = 100.0
CHARACTER_RANK_NON_SCROLL_FIRST_CENTER_Y = 146.5
CHARACTER_RANK_SCROLL_VIEWPORT = (24.0, 104.0, 884.0, 524.0)
CHARACTER_RANK_SCROLL_CONTENT_SIZE = (860, 685)
CHARACTER_RANK_SCROLL_FIRST_CENTER_Y = 42.0
# Scrollbar.size of the scroll variant's prefab (value 1, i.e. scrolled to the top).
CHARACTER_RANK_SCROLLBAR_SIZE = 0.61314
# StoryFavorite ListView (JP 7.1.0): RectMask2D clip, cell columns, first row and row step.
STORY_FAVORITE_CLIP = (25.0, 66.95, 883.8, 812.95)
STORY_FAVORITE_VIEWPORT_H = 696.0
STORY_FAVORITE_CELL_X = (40.0, 467.0)
STORY_FAVORITE_FIRST_Y = 99.95
STORY_FAVORITE_ROW_STEP = 196.0
STORY_FAVORITE_CELL_SIZE = (403.0, 172.0)

# TextMeshPro faceInfo of the FOT-RodinNTLGPro SDF assets, in em (equal to the fonts' hhea).
TMP_ASCENT_EM = 0.88
TMP_DESCENT_EM = -0.12
TMP_LINE_HEIGHT_EM = 2.0


@dataclass(frozen=True, slots=True)
class GeneralFontRef:
    name: str = "FOT-RodinNTLGPro-DB"
    bold: bool = True


GENERAL_FONT = GeneralFontRef()
GENERAL_FONT_EB = GeneralFontRef("FOT-RodinNTLGPro-EB")

# Prefab colours (JP 7.1.0): body text base_dbl, titles, the event-limit red and white labels.
GENERAL_TEXT_COLOR: Color = (68, 68, 102, 255)
GENERAL_TITLE_COLOR: Color = (85, 85, 119, 255)
GENERAL_LIMIT_COLOR: Color = (255, 51, 102, 255)
GENERAL_WHITE: Color = (255, 255, 255, 255)
GENERAL_LINE_TINT: Tint = (0.6549, 0.6549, 0.7373, 1.0)
GENERAL_LABEL_TINT: Tint = (0.7373, 0.7373, 0.8157, 1.0)
GENERAL_PANEL_TINT: Tint = (1.0, 1.0, 1.0, 0.502)
GENERAL_TAB_BASE_TINT: Tint = (0.7373, 0.7373, 0.8157, 0.902)
GENERAL_TAB_SELECT_TINT: Tint = (0.902, 0.902, 0.9373, 0.902)
MUSIC_DIFFICULTY_FIRST_X = 26.0
MUSIC_DIFFICULTY_SLOT_W = 128.0
MUSIC_DIFFICULTY_SPACING = 8.0
MUSIC_DIFFICULTY_TAGS: tuple[tuple[str, str, Tint], ...] = (
    ("easy", "EASY", (0.06667, 0.8667, 0.4667, 1.0)),
    ("normal", "NORMAL", (0.2, 0.8, 1.0, 1.0)),
    ("hard", "HARD", (1.0, 0.8, 0.0, 1.0)),
    ("expert", "EXPERT", (1.0, 0.2667, 0.4667, 1.0)),
    ("master", "MASTER", (0.8, 0.2, 1.0, 1.0)),
)


@dataclass(frozen=True, slots=True)
class GeneralPrefabPalette:
    input_tint: Tint
    dark_tint: Tint
    total_line_tint: Tint
    text: Color
    label_text: Color


@dataclass(frozen=True, slots=True)
class GeneralSpriteOp:
    name: str
    rect: Rect
    tint: Tint | None = None
    sliced_border: tuple[int, int, int, int] | None = None
    sampling: Sampling = "lanczos"
    resource_policy: ResourcePolicy = "optional"
    fallback: GeneralRoundedRectOp | None = None

    def __post_init__(self) -> None:
        if self.resource_policy == "fallback" and self.fallback is None:
            raise ValueError("a fallback sprite resource needs a fallback operation")
        if self.resource_policy != "fallback" and self.fallback is not None:
            raise ValueError("a sprite fallback is only valid with resource_policy='fallback'")


@dataclass(frozen=True, slots=True)
class GeneralRoundedRectOp:
    rect: Rect
    radius: float
    fill: Color | None
    outline: Color | None = None
    width: int = 1
    round_coordinates: bool = False


@dataclass(frozen=True, slots=True)
class GeneralAssetImageOp:
    resource_key: str
    path: AssetPath | None
    rect: Rect
    sampling: Sampling = "lanczos"
    fit: ImageFit = "stretch"
    align: tuple[float, float] = (0.5, 0.5)
    clip_radius: float | None = None
    resource_policy: ResourcePolicy = "optional"
    fallback: GeneralRoundedRectOp | None = None

    def __post_init__(self) -> None:
        if self.fit not in {"stretch", "cover"}:
            raise ValueError(f"unsupported GeneralContentView image fit: {self.fit}")
        if not all(0.0 <= value <= 1.0 for value in self.align):
            raise ValueError("GeneralContentView image alignment must stay inside 0..1")
        if self.clip_radius is not None and self.clip_radius < 0.0:
            raise ValueError("GeneralContentView image clip radius cannot be negative")
        if self.resource_policy == "fallback" and self.fallback is None:
            raise ValueError("a fallback image resource needs a fallback operation")
        if self.resource_policy != "fallback" and self.fallback is not None:
            raise ValueError("an image fallback is only valid with resource_policy='fallback'")


@dataclass(frozen=True, slots=True)
class GeneralTextOp:
    text: str
    pos: tuple[float, float]
    size: float
    fill: Color
    anchor: str | None = None
    font: GeneralFontRef = GENERAL_FONT
    # TMP characterSpacing in pixels, added between characters.
    letter_spacing: float = 0.0


@dataclass(frozen=True, slots=True)
class GeneralSpriteChoiceOp:
    """First available Unity sprite, with a text fallback when none are mounted."""

    names: tuple[str, ...]
    rect: Rect
    tint: Tint | None = None
    sampling: Sampling = "lanczos"
    fallback_text: GeneralTextOp | None = None

    def __post_init__(self) -> None:
        if not self.names or any(not str(name).strip() for name in self.names):
            raise ValueError("a GeneralContentView sprite choice needs non-empty names")


@dataclass(frozen=True, slots=True)
class GeneralViewportOp:
    """A natural-size child canvas hard-cropped into a viewport on its parent.

    Pillow's character-rank scroll prefab draws every row into a 860×685 content image before
    cropping its first 420 pixels. Keeping both sizes in the shared operation makes adapters
    replay every child—including fully clipped rows—rather than silently pruning dependencies.
    """

    offset: tuple[float, float]
    viewport_size: tuple[int, int]
    content_size: tuple[int, int]
    children: tuple[GeneralPrefabOp, ...]

    def __post_init__(self) -> None:
        if min(*self.viewport_size, *self.content_size) <= 0:
            raise ValueError("a GeneralContentView viewport needs positive dimensions")
        if self.viewport_size[0] > self.content_size[0] or self.viewport_size[1] > self.content_size[1]:
            raise ValueError("a GeneralContentView viewport cannot exceed its content canvas")


GeneralPrefabOp: TypeAlias = (
    GeneralSpriteOp
    | GeneralSpriteChoiceOp
    | GeneralRoundedRectOp
    | GeneralAssetImageOp
    | GeneralTextOp
    | GeneralViewportOp
)


@dataclass(frozen=True, slots=True)
class GeneralPrefabDisplayList:
    file_name: str
    size: tuple[int, int]
    ops: tuple[GeneralPrefabOp, ...]


class GeneralTextMetrics(Protocol):
    """Font measurements required by the shared fit/wrap layout."""

    def text_bbox(
        self,
        text: str,
        font: GeneralFontRef,
        size: int,
    ) -> tuple[float, float, float, float]: ...


def rect_transform_box(
    parent_size: tuple[float, float],
    anchor_min: tuple[float, float],
    anchor_max: tuple[float, float],
    anchored_position: tuple[float, float],
    size_delta: tuple[float, float],
    pivot: tuple[float, float],
) -> Rect:
    """Resolve a Unity ``RectTransform`` into a top-left-origin rectangle."""

    parent_w, parent_h = parent_size
    ax0, ay0 = anchor_min
    ax1, ay1 = anchor_max
    pos_x, pos_y = anchored_position
    size_x, size_y = size_delta
    pivot_x, pivot_y = pivot
    width = (ax1 - ax0) * parent_w + size_x
    height = (ay1 - ay0) * parent_h + size_y
    anchor_ref_x = ax0 * parent_w + (ax1 - ax0) * parent_w * pivot_x
    anchor_ref_y = ay0 * parent_h + (ay1 - ay0) * parent_h * pivot_y
    pivot_unity_x = anchor_ref_x + pos_x
    pivot_unity_y = anchor_ref_y + pos_y
    left = pivot_unity_x - width * pivot_x
    bottom = pivot_unity_y - height * pivot_y
    return (left, parent_h - (bottom + height), left + width, parent_h - bottom)


def _text_size(metrics: GeneralTextMetrics, text: str, font: GeneralFontRef, size: int) -> tuple[float, float]:
    left, top, right, bottom = metrics.text_bbox(text, font, size)
    return right - left, bottom - top


def _fit_text_op(
    metrics: GeneralTextMetrics,
    box: Rect,
    text: str,
    *,
    max_size: int,
    min_size: int = 12,
    fill: Color,
    anchor: str = "lm",
    font: GeneralFontRef = GENERAL_FONT,
) -> GeneralTextOp:
    left, top, right, bottom = (round(value) for value in box)
    if anchor.startswith("r"):
        x = right
    elif anchor.startswith("m"):
        x = (left + right) // 2
    else:
        x = left

    for size in range(max_size, min_size - 1, -1):
        width, height = _text_size(metrics, text, font, size)
        if width <= right - left and height <= bottom - top:
            y = (top + bottom) // 2 if anchor.endswith("m") else top
            return GeneralTextOp(text, (x, y), size, fill, anchor, font)

    # Preserve PNGRenderer.draw_fit_text's historical fallback: even a non-middle anchor
    # receives the vertical midpoint when no candidate size fits.
    return GeneralTextOp(text, (x, (top + bottom) // 2), min_size, fill, anchor, font)


def _wrap_tokens(raw_line: str) -> list[str]:
    tokens: list[str] = []
    token = ""
    for char in raw_line:
        if char.isascii() and (char.isalnum() or char in "._-@:/#"):
            token += char
            continue
        if token:
            tokens.append(token)
            token = ""
        tokens.append(char)
    if token:
        tokens.append(token)
    return tokens


def _wrapped_text_width(
    metrics: GeneralTextMetrics,
    value: str,
    font: GeneralFontRef,
    size: int,
) -> float:
    return _text_size(metrics, value, font, size)[0]


def _append_wrapped_token(
    lines: list[str],
    line: str,
    token: str,
    metrics: GeneralTextMetrics,
    font: GeneralFontRef,
    size: int,
    max_width: int,
) -> str:
    if _wrapped_text_width(metrics, token, font, size) <= max_width:
        return line + token
    for char in token:
        trial = line + char
        if line and _wrapped_text_width(metrics, trial, font, size) > max_width:
            lines.append(line)
            line = char
        else:
            line = trial
    return line


def _wrap_text(
    metrics: GeneralTextMetrics,
    text: str,
    font: GeneralFontRef,
    size: int,
    max_width: int,
) -> list[str]:
    """The existing GeneralContentView greedy CJK/Latin wrapping, kept byte-for-byte in intent."""
    lines: list[str] = []
    for raw_line in text.splitlines() or [""]:
        line = ""
        for token in _wrap_tokens(raw_line):
            trial = line + token
            if line and _wrapped_text_width(metrics, trial, font, size) > max_width:
                lines.append(line)
                line = ""
            line = _append_wrapped_token(lines, line, token, metrics, font, size, max_width)
        lines.append(line)
    return lines


def _text_advance(metrics: GeneralTextMetrics, text: str, font: GeneralFontRef, size: float) -> float:
    """Pen advance of ``text`` (what TMP aligns on); ink width when the metrics cannot say."""

    advance = getattr(metrics, "text_advance", None)
    if callable(advance):
        return float(advance(text, font, size))
    left, _top, right, _bottom = metrics.text_bbox(text, font, size)
    return float(right - left)


# TMP Settings line-breaking rules of the game (Resources "LineBreaking Leading Characters" and
# "LineBreaking Following Characters", JP 7.1.0). A leading character never ends a line; a line
# never starts with a following character.
TMP_LEADING_CHARACTERS = frozenset('([｛〔〈《「『【〘〖〝‘“｟«$—…‥〳〴〵\\［（{£¥"々〇〉》」＄｠￥￦ #')
TMP_FOLLOWING_CHARACTERS = frozenset(
    ")]｝〕〉》」』】〙〗〟’”｠»ヽヾーァィゥェォッャュョヮヵヶぁぃぅぇぉっゃゅょゎゕゖㇰㇱㇲㇳㇴㇵㇶㇷㇸㇹㇺㇻㇼㇽㇾㇿ"
    '々〻‐゠–〜?!‼⁇⁈⁉・、%,.:;。！？］）：；＝}¢°"†‡℃〆％，．'
)
_TMP_NON_BREAKING = frozenset({0xA0, 0x2007, 0x2011, 0x202F, 0x2060})


@dataclass(frozen=True)
class _TMPGlyph:
    char: str
    size: float
    fill: Color
    # TMP <cspace> in pixels, added after this character.
    cspace: float = 0.0
    # Pen advance of a <space=N> element (drawn as nothing).
    space_advance: float | None = None


def _tmp_is_cjk(code: int) -> bool:
    """TMP 3.0.6 GenerateTextMesh CJK test (Hangul included: modern Hangul rules are off)."""

    return (
        0x1100 < code < 0x11FF
        or 0x2E80 < code < 0x9FFF
        or 0xA960 < code < 0xA97F
        or 0xAC00 < code < 0xD7FF
        or 0xF900 < code < 0xFAFF
        or 0xFE30 < code < 0xFE4F
        or 0xFF00 < code < 0xFFEF
    )


def _tmp_glyph_lines(text: str, size: float, fill: Color) -> list[list[_TMPGlyph]]:
    """Run ``text`` through TMP's rich-text parser (the TMP components have richText on).

    Colour, alpha, size, case and <cspace>/<space> tags shape the glyphs; tags TMP accepts are
    consumed and never drawn. Bold/italic/underline/strike, <sprite> and <pos> are not drawn
    by the prefab text path.
    """

    from src.sekai.profile.custom_profile.svg import (
        TMP_POS_SENTINEL,
        TMP_SPACE_SENTINEL,
        TMP_SPRITE_SENTINEL,
        TextBreak,
        TextRun,
        TextStyle,
        parse_tmp_text,
    )

    base = TextStyle(
        color="#{:02x}{:02x}{:02x}".format(*fill[:3]),
        alpha=fill[3] / 255.0,
        size=float(size),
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
    lines: list[list[_TMPGlyph]] = [[]]
    for token in parse_tmp_text(text, base):
        if isinstance(token, TextBreak):
            lines.append([])
            continue
        if not isinstance(token, TextRun):
            continue
        style = token.style
        value = style.color.lstrip("#")
        rgb = tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))
        glyph_fill = (*rgb, max(0, min(255, round(style.alpha * 255))))
        for char in token.text:
            if char == TMP_SPACE_SENTINEL:
                lines[-1].append(_TMPGlyph(" ", style.size, glyph_fill, 0.0, style.space_advance))
            elif char in (TMP_POS_SENTINEL, TMP_SPRITE_SENTINEL):
                continue
            else:
                lines[-1].append(_TMPGlyph(char, style.size, glyph_fill, style.cspace))
    return lines


def _tmp_segments(glyphs: list[_TMPGlyph]) -> list[list[_TMPGlyph]]:
    segments: list[list[_TMPGlyph]] = []
    for glyph in glyphs:
        if (
            segments
            and glyph.space_advance is None
            and segments[-1][-1].space_advance is None
            and (segments[-1][-1].size, segments[-1][-1].fill) == (glyph.size, glyph.fill)
        ):
            segments[-1].append(glyph)
        else:
            segments.append([glyph])
    return segments


def _tmp_glyph_width(
    metrics: GeneralTextMetrics,
    glyphs: list[_TMPGlyph],
    font: GeneralFontRef,
    spacing: float,
) -> float:
    """TMP lineInfo.maxAdvance: pen advance to the last glyph, without its trailing spacing."""

    if not glyphs:
        return 0.0
    width = 0.0
    for segment in _tmp_segments(glyphs):
        if segment[0].space_advance is not None:
            width += segment[0].space_advance
        else:
            width += _text_advance(metrics, "".join(glyph.char for glyph in segment), font, segment[0].size)
        width += sum(spacing + glyph.cspace for glyph in segment)
    return width - spacing - glyphs[-1].cspace


def _tmp_visible_end(glyphs: list[_TMPGlyph]) -> int:
    end = len(glyphs)
    while end and glyphs[end - 1].space_advance is None and glyphs[end - 1].char.isspace():
        end -= 1
    return end


def _tmp_wrap_glyphs(glyphs: list[_TMPGlyph], width_of, max_width: float) -> list[list[_TMPGlyph]]:
    """TMP word wrap (GenerateTextMesh with enableWordWrapping).

    A break may follow whitespace, U+200B, '-' or U+00AD (not the non-breaking spaces), and a
    CJK character unless it is a leading character or the next one is a following character.
    While a line has no such opportunity yet (its first word), every character is one. On
    overflow the line ends at the last opportunity; trailing whitespace takes no width.
    """

    lines: list[list[_TMPGlyph]] = []
    start = 0
    count = len(glyphs)
    while start < count:
        last_break: int | None = None
        first_word = True
        index = start
        while index < count:
            line = glyphs[start : index + 1]
            if index > start and width_of(line[: _tmp_visible_end(line)]) > max_width + 1e-4:
                break
            glyph = glyphs[index]
            code = ord(glyph.char[0]) if glyph.char else 0
            if (glyph.char.isspace() or code in (0x200B, 0x2D, 0xAD)) and code not in _TMP_NON_BREAKING:
                last_break = index
                first_word = False
            elif _tmp_is_cjk(code):
                following = index + 1 < count and glyphs[index + 1].char in TMP_FOLLOWING_CHARACTERS
                if glyph.char not in TMP_LEADING_CHARACTERS:
                    if not following:
                        last_break = index
                        first_word = False
                    if first_word:
                        last_break = index
                elif first_word and index == start:
                    last_break = index
            elif first_word:
                last_break = index
            index += 1
        if index >= count:
            lines.append(glyphs[start:])
            break
        end = last_break + 1 if last_break is not None and last_break >= start else max(index, start + 1)
        lines.append(glyphs[start:end])
        start = end
    return [
        line[: _tmp_visible_end(line)] if line_index < len(lines) - 1 else line for line_index, line in enumerate(lines)
    ]


def _tmp_autosize(fits, base: float, min_size: float, max_size: float, max_iterations: int = 100) -> float:
    """TMP_Text auto-size search (TextMeshPro 3.x GenerateTextMesh).

    The point size starts at the base size clamped to the range; an overflow halves the gap to
    the lower bound, a fit halves the gap to the upper bound, sizes snap to 1/20, and the search
    stops once the bounds are within 0.051.
    """

    size = min(max(base, min_size), max_size)
    upper, lower = max_size, min_size
    for _ in range(max_iterations):
        if not fits(size):
            if size <= min_size:
                return size
            upper = size
            size = max(int((size - max((size - lower) / 2.0, 0.05)) * 20.0 + 0.5) / 20.0, min_size)
            continue
        if size < max_size and upper - lower > 0.051:
            lower = size
            size = min(int((size + max((upper - size) / 2.0, 0.05)) * 20.0 + 0.5) / 20.0, max_size)
            continue
        return size
    return size


def _tmp_text_ops(
    metrics: GeneralTextMetrics,
    box: Rect,
    text: str,
    *,
    size: float,
    fill: Color,
    align: Literal["L", "C", "R"] = "C",
    valign: Literal["T", "M", "B"] = "M",
    font: GeneralFontRef = GENERAL_FONT,
    char_spacing: float = 0.0,
    line_spacing: float = 0.0,
    wrap: bool = False,
    autosize: tuple[float, float] | None = None,
    truncate: bool = False,
) -> list[GeneralTextOp]:
    """Lay out one TextMeshPro text box the way TMP does, as baseline-anchored runs.

    ``char_spacing`` and ``line_spacing`` are TMP's em/100 settings (scaled by the component's
    font size). Line metrics come from the font asset's faceInfo (ascent 0.88, descent -0.12,
    line height 2.0 em). Middle alignment centres the block from the first line's ascender to
    the last line's descender; horizontal alignment uses pen advances. Overflow mode Overflow
    draws text outside the box unchanged; Truncate drops the characters that do not fit.
    """

    if not text:
        return []
    left, top, right, bottom = box
    width = right - left
    height = bottom - top

    def layout(point_size: float) -> tuple[float, list[list[_TMPGlyph]]]:
        spacing = char_spacing * point_size * 0.01
        scale = point_size / float(size)
        lines: list[list[_TMPGlyph]] = []
        for raw_line in _tmp_glyph_lines(text, size, fill):
            # Tag sizes are absolute; only the component size follows auto-size.
            scaled = [glyph if math.isclose(scale, 1.0) else _scaled_glyph(glyph, scale, size) for glyph in raw_line]
            if wrap:
                lines.extend(
                    _tmp_wrap_glyphs(scaled, lambda glyphs: _tmp_glyph_width(metrics, glyphs, font, spacing), width)
                )
            else:
                lines.append(scaled)
        return spacing, lines

    def line_advance(point_size: float) -> float:
        return (TMP_LINE_HEIGHT_EM + line_spacing * 0.01) * point_size

    if autosize is not None:

        def fits(point_size: float) -> bool:
            spacing, lines = layout(point_size)
            block = (TMP_ASCENT_EM - TMP_DESCENT_EM) * point_size + line_advance(point_size) * (len(lines) - 1)
            widest = max(_tmp_glyph_width(metrics, line[: _tmp_visible_end(line)], font, spacing) for line in lines)
            return widest <= width + 1e-4 and block <= height + 1e-4

        size_used = _tmp_autosize(fits, size, autosize[0], autosize[1])
    else:
        size_used = float(size)

    spacing, lines = layout(size_used)
    if truncate:
        lines = [_tmp_truncate(metrics, line, font, spacing, width) for line in lines]
    advance = line_advance(size_used)
    count = len(lines)
    if valign == "T":
        first_baseline = top + TMP_ASCENT_EM * size_used
    elif valign == "B":
        first_baseline = bottom + TMP_DESCENT_EM * size_used - advance * (count - 1)
    else:
        first_baseline = (
            (top + bottom) / 2.0 + (TMP_ASCENT_EM + TMP_DESCENT_EM) / 2.0 * size_used - advance * (count - 1) / 2.0
        )
    ops: list[GeneralTextOp] = []
    for index, line in enumerate(lines):
        visible = line[: _tmp_visible_end(line)]
        if not visible:
            continue
        baseline = first_baseline + index * advance
        segments = _tmp_segments(visible)
        if len(segments) == 1:
            x, anchor = {"L": (left, "ls"), "C": ((left + right) / 2.0, "ms"), "R": (right, "rs")}[align]
            text_value = "".join(glyph.char for glyph in visible)
            if text_value.strip():
                ops.append(
                    GeneralTextOp(
                        text_value,
                        (x, baseline),
                        visible[0].size,
                        visible[0].fill,
                        anchor,
                        font,
                        spacing + visible[0].cspace,
                    )
                )
            continue
        line_width = _tmp_glyph_width(metrics, visible, font, spacing)
        x = {"L": left, "C": (left + right - line_width) / 2.0, "R": right - line_width}[align]
        for segment in segments:
            if segment[0].space_advance is not None:
                x += segment[0].space_advance + spacing
                continue
            text_value = "".join(glyph.char for glyph in segment)
            if text_value.strip():
                ops.append(
                    GeneralTextOp(
                        text_value,
                        (x, baseline),
                        segment[0].size,
                        segment[0].fill,
                        "ls",
                        font,
                        spacing + segment[0].cspace,
                    )
                )
            x += _tmp_glyph_width(metrics, segment, font, spacing) + spacing + segment[-1].cspace
    return ops


def _scaled_glyph(glyph: _TMPGlyph, scale: float, base_size: float) -> _TMPGlyph:
    if glyph.size != base_size:
        return glyph
    return _TMPGlyph(glyph.char, glyph.size * scale, glyph.fill, glyph.cspace, glyph.space_advance)


def _tmp_truncate(
    metrics: GeneralTextMetrics,
    line: list[_TMPGlyph],
    font: GeneralFontRef,
    spacing: float,
    width: float,
) -> list[_TMPGlyph]:
    end = len(line)
    while end and _tmp_glyph_width(metrics, line[:end], font, spacing) > width + 1e-4:
        end -= 1
    return line[:end]


def _input_base(rect: Rect, palette: GeneralPrefabPalette) -> GeneralSpriteOp:
    return GeneralSpriteOp("bg_base_r16_wh", rect, tint=palette.input_tint, sliced_border=(21, 21, 21, 21))


def _edit_user_name_ops(
    size: tuple[float, float],
    profile_context: Mapping[str, Any],
    metrics: GeneralTextMetrics,
    palette: GeneralPrefabPalette,
) -> list[GeneralPrefabOp]:
    """EditUserName (548x64): viewer mode hides the pen icon; TextBox DB 32, L/M, no wrap."""

    name = str((profile_context.get("user") or {}).get("name", "") or "")
    name = "".join(char for char in name if char.isprintable())
    return [
        _input_base((0.0, 0.0, float(size[0]), float(size[1])), palette),
        *_tmp_text_ops(metrics, (38.0, 16.0, 547.0, 48.0), name, size=32, align="L", fill=GENERAL_TEXT_COLOR),
    ]


def _x_ops(
    profile_context: Mapping[str, Any],
    labels: Mapping[str, str],
    metrics: GeneralTextMetrics,
    palette: GeneralPrefabPalette,
) -> list[GeneralPrefabOp]:
    """X (823x76): id field, white X logo, a separate "@", and the "Xへ" button (always drawn)."""

    twitter_id = str((profile_context.get("userProfile") or {}).get("twitterId", "") or "")
    return [
        _input_base((0.0, 6.0, 546.0, 70.0), palette),
        GeneralSpriteOp("icon_X", (42.2, 21.0, 76.2, 55.0)),
        *_tmp_text_ops(metrics, (91.0, 20.0, 127.0, 56.0), "@", size=32, fill=GENERAL_TEXT_COLOR),
        *_tmp_text_ops(
            metrics,
            (127.25, 6.0, 483.75, 68.5),
            twitter_id,
            size=32,
            align="L",
            fill=GENERAL_TEXT_COLOR,
            autosize=(18.0, 32.0),
        ),
        GeneralSpriteOp("btn_round_h56_wh", (557.5, 2.0, 827.5, 74.0), sliced_border=(39, 34, 39, 34)),
        *_tmp_text_ops(
            metrics,
            (581.5, 2.0, 803.5, 74.0),
            labels.get("twitter", ""),
            size=32,
            font=GENERAL_FONT_EB,
            fill=GENERAL_TEXT_COLOR,
            truncate=True,
        ),
    ]


def _comment_ops(
    profile_context: Mapping[str, Any],
    labels: Mapping[str, str],
    metrics: GeneralTextMetrics,
    palette: GeneralPrefabPalette,
) -> list[GeneralPrefabOp]:
    """Comment (638x190.5): EB title, input base, wrapped DB 32 field (cs 15.25, ls -80)."""

    comment = str((profile_context.get("userProfile") or {}).get("word", "") or "")
    return [
        *_tmp_text_ops(
            metrics,
            (-6.5, -2.5, 93.5, 29.5),
            labels.get("comment_title", ""),
            size=32,
            font=GENERAL_FONT_EB,
            fill=GENERAL_TITLE_COLOR,
            char_spacing=-5.0,
            wrap=True,
        ),
        _input_base((0.0, 50.0, 638.0, 190.5), palette),
        *_tmp_text_ops(
            metrics,
            (16.0, 79.0, 578.0, 161.5),
            comment,
            size=32,
            align="L",
            valign="T",
            fill=GENERAL_TEXT_COLOR,
            char_spacing=15.25,
            line_spacing=-80.0,
            wrap=True,
        ),
    ]


def _total_power_ops(
    profile_context: Mapping[str, Any],
    labels: Mapping[str, str],
    metrics: GeneralTextMetrics,
    palette: GeneralPrefabPalette,
    total_power_limit: int | None,
) -> list[GeneralPrefabOp]:
    """TotalPower (752x76) through DeckTotalPowerView.Setup.

    The shown value is min(total, the current event's upperTotalPower); when that limits it,
    the WithEventLimit root draws the red value and the "イベント制限" caption instead.
    """

    total = profile_context.get("totalPower") or {}
    value = int(total.get("totalPower", 0) or 0) if isinstance(total, Mapping) else 0
    shown = min(value, total_power_limit) if total_power_limit is not None else value
    ops: list[GeneralPrefabOp] = [
        *_tmp_text_ops(
            metrics,
            (-3.0, 10.0, 97.0, 66.0),
            labels.get("total_power", ""),
            size=32,
            font=GENERAL_FONT_EB,
            fill=GENERAL_TITLE_COLOR,
            wrap=True,
        ),
        GeneralSpriteOp("bg_base_wh", (107.0, 22.0, 111.0, 54.0), tint=palette.total_line_tint),
        GeneralSpriteOp("icon_deckPower_wh", (127.0, 17.0, 163.0, 59.0), tint=palette.dark_tint),
    ]
    if shown < value:
        ops.extend(
            (
                GeneralSpriteOp(
                    "bg_base_r8_wh",
                    (179.0, 7.5, 311.0, 33.5),
                    tint=GENERAL_LIMIT_COLOR,
                    sliced_border=(11, 11, 11, 11),
                ),
                *_tmp_text_ops(
                    metrics,
                    (183.0, 10.5, 307.0, 30.5),
                    labels.get("total_power_limit", ""),
                    size=20,
                    fill=GENERAL_WHITE,
                    wrap=True,
                ),
                *_tmp_text_ops(
                    metrics,
                    (32.0, 36.0, 312.0, 68.0),
                    str(shown),
                    size=32,
                    align="R",
                    fill=GENERAL_LIMIT_COLOR,
                    wrap=True,
                    autosize=(18.0, 72.0),
                ),
            )
        )
    else:
        ops.extend(
            _tmp_text_ops(
                metrics,
                (32.5, 22.0, 312.5, 54.0),
                str(shown),
                size=32,
                align="R",
                fill=GENERAL_TITLE_COLOR,
                wrap=True,
                autosize=(18.0, 72.0),
            )
        )
    ops.extend(
        (
            GeneralSpriteOp("btn_circle_h56_wh", (326.6, 2.0, 398.6, 74.0)),
            GeneralSpriteOp("icon_infomation_wh", (358.6, 22.0, 366.6, 52.0), tint=palette.dark_tint),
        )
    )
    return ops


def _format_count(labels: Mapping[str, str], value: Any) -> str:
    """WordingManager.GetFormat(WORD_COUNT, count.ToString()); a missing count leaves {0} empty."""

    return labels.get("count_format", "{0}").replace("{0}", "" if value is None else str(int(value or 0)))


def _multi_live_ops(
    profile_context: Mapping[str, Any],
    labels: Mapping[str, str],
    metrics: GeneralTextMetrics,
) -> list[GeneralPrefabOp]:
    """MultiLive (860x166): MVP count right-aligned to 408, SUPER STAR count left-aligned from 591."""

    data = profile_context.get("userMultiLiveTopScoreCount")
    data = data if isinstance(data, Mapping) else {}
    return [
        GeneralSpriteOp(
            "bg_base_r20_wh", (0.0, 0.0, 860.0, 166.0), tint=GENERAL_PANEL_TINT, sliced_border=(24, 24, 24, 24)
        ),
        *_tmp_text_ops(
            metrics,
            (31.0, 20.0, 261.0, 56.0),
            labels.get("multi_live_title", ""),
            size=32,
            align="L",
            font=GENERAL_FONT_EB,
            fill=GENERAL_TITLE_COLOR,
            wrap=True,
        ),
        GeneralSpriteOp("bg_base_wh", (24.0, 61.0, 848.0, 65.0), tint=GENERAL_LINE_TINT),
        GeneralSpriteOp(
            "bg_base_r20_wh", (23.5, 88.5, 144.5, 145.5), tint=GENERAL_LABEL_TINT, sliced_border=(24, 24, 24, 24)
        ),
        *_tmp_text_ops(
            metrics,
            (23.5, 88.5, 144.5, 145.5),
            labels.get("mvp", "MVP"),
            size=32,
            font=GENERAL_FONT_EB,
            fill=GENERAL_WHITE,
            wrap=True,
        ),
        *_tmp_text_ops(
            metrics,
            (145.5, 88.5, 408.0, 145.5),
            _format_count(labels, data.get("mvp")),
            size=32,
            align="R",
            fill=GENERAL_TEXT_COLOR,
            wrap=True,
        ),
        GeneralSpriteOp(
            "bg_base_r20_wh", (455.5, 88.5, 576.5, 145.5), tint=GENERAL_LABEL_TINT, sliced_border=(24, 24, 24, 24)
        ),
        *_tmp_text_ops(
            metrics,
            (455.5, 88.5, 576.5, 145.5),
            labels.get("super_star", "SUPER\nSTAR"),
            size=24,
            font=GENERAL_FONT_EB,
            fill=GENERAL_WHITE,
            line_spacing=-100.0,
            wrap=True,
        ),
        *_tmp_text_ops(
            metrics,
            (591.0, 88.5, 791.0, 145.5),
            _format_count(labels, data.get("superStar")),
            size=32,
            align="L",
            fill=GENERAL_TEXT_COLOR,
            wrap=True,
        ),
    ]


def _challenge_live_ops(
    profile_context: Mapping[str, Any],
    labels: Mapping[str, str],
    metrics: GeneralTextMetrics,
    asset_paths: Mapping[str, AssetPath | None],
) -> list[GeneralPrefabOp]:
    """ChallengeLive (860x178): with no solo result the icon is hidden and the score is "0"."""

    data = profile_context.get("userChallengeLiveSoloResult")
    data = data if isinstance(data, Mapping) else {}
    # ChallengeLiveView: no solo result hides the character icon and shows a score of 0.
    has_result = int(data.get("characterId", 0) or 0) > 0
    score = str(int(data.get("highScore", 0) or 0)) if has_result else "0"
    ops: list[GeneralPrefabOp] = [
        GeneralSpriteOp(
            "bg_base_r20_wh", (0.0, 0.0, 860.0, 178.0), tint=GENERAL_PANEL_TINT, sliced_border=(24, 24, 24, 24)
        ),
        *_tmp_text_ops(
            metrics,
            (31.0, 19.5, 291.0, 55.5),
            labels.get("challenge_live_title", ""),
            size=32,
            align="L",
            font=GENERAL_FONT_EB,
            fill=GENERAL_TITLE_COLOR,
            wrap=True,
        ),
        GeneralSpriteOp("bg_base_wh", (24.0, 62.5, 848.0, 66.5), tint=GENERAL_LINE_TINT),
        GeneralSpriteOp(
            "bg_base_r20_wh", (23.25, 94.0, 144.75, 151.0), tint=GENERAL_LABEL_TINT, sliced_border=(24, 24, 24, 24)
        ),
        *_tmp_text_ops(
            metrics,
            (23.25, 94.0, 144.75, 151.0),
            labels.get("challenge_live_solo", ""),
            size=32,
            font=GENERAL_FONT_EB,
            fill=GENERAL_WHITE,
            wrap=True,
        ),
    ]
    if has_result:
        ops.append(
            GeneralAssetImageOp(
                "challenge_character_icon",
                asset_paths.get("challenge_character_icon"),
                (164.0, 79.5, 250.0, 165.5),
                resource_policy="optional",
            )
        )
    ops.extend(
        _tmp_text_ops(
            metrics,
            (218.0, 79.5, 418.0, 165.5),
            score,
            size=32,
            align="R",
            fill=GENERAL_TEXT_COLOR,
            wrap=True,
        )
    )
    return ops


def _music_clear_count_map(profile_context: Mapping[str, Any]) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for row in profile_context.get("userMusicDifficultyClearCount", []) or []:
        if not isinstance(row, dict):
            continue
        difficulty = str(row.get("musicDifficultyType", row.get("musicDifficulty", "")) or "").lower()
        if difficulty:
            result[difficulty] = {
                "liveClear": int(row.get("liveClear", 0) or 0),
                "fullCombo": int(row.get("fullCombo", 0) or 0),
                "allPerfect": int(row.get("allPerfect", 0) or 0),
            }
    return result


def _difficulty_row_ops(
    metrics: GeneralTextMetrics,
    counts: Mapping[str, Mapping[str, int]],
    key: str,
    *,
    top: float,
    dot_center_y: float,
    append_tag_top: float,
    append_count_top: float,
) -> list[GeneralPrefabOp]:
    """Five 128-wide difficulty slots (HorizontalLayout, spacing 8), the dotted divider and Append."""

    ops: list[GeneralPrefabOp] = []
    for index, (difficulty, label, tint) in enumerate(MUSIC_DIFFICULTY_TAGS):
        left = MUSIC_DIFFICULTY_FIRST_X + index * (MUSIC_DIFFICULTY_SLOT_W + MUSIC_DIFFICULTY_SPACING)
        right = left + MUSIC_DIFFICULTY_SLOT_W
        tag = (left, top + 55.0, right, top + 95.0)
        ops.append(GeneralSpriteOp("bg_base_r8_wh", tag, tint=tint, sliced_border=(11, 11, 11, 11)))
        ops.extend(_tmp_text_ops(metrics, tag, label, size=24, font=GENERAL_FONT_EB, fill=GENERAL_WHITE))
        value = int((counts.get(difficulty) or {}).get(key, 0) or 0)
        ops.extend(
            _tmp_text_ops(
                metrics, (left, top + 101.0, right, top + 133.0), str(value), size=32, fill=GENERAL_TITLE_COLOR
            )
        )
    # DotLine: Tiled line_dot_h4_wh (8x4) over 80 px, rotated 90 degrees; tiles start at the bottom.
    bottom = dot_center_y + 40.0
    for tile in range(10):
        ops.append(
            GeneralSpriteOp(
                "line_dot_h4_wh_v",
                (710.0, bottom - 8.0 * (tile + 1), 714.0, bottom - 8.0 * tile),
                tint=GENERAL_LINE_TINT,
                sampling="nearest",
            )
        )
    tag = (726.0, append_tag_top, 854.0, append_tag_top + 40.0)
    ops.append(GeneralSpriteOp("music_difficulty_append_tag", tag, sampling="bilinear"))
    ops.extend(_tmp_text_ops(metrics, tag, "APPEND", size=24, font=GENERAL_FONT_EB, fill=GENERAL_WHITE))
    value = int((counts.get("append") or {}).get(key, 0) or 0)
    ops.extend(
        _tmp_text_ops(
            metrics,
            (726.0, append_count_top, 854.0, append_count_top + 32.0),
            str(value),
            size=32,
            fill=GENERAL_TITLE_COLOR,
        )
    )
    return ops


def _music_clear_info_ops(
    profile_context: Mapping[str, Any],
    labels: Mapping[str, str],
    metrics: GeneralTextMetrics,
) -> list[GeneralPrefabOp]:
    """MusicClearInfo (880x380): Clear and FullCombo blocks, every difficulty always shown."""

    counts = _music_clear_count_map(profile_context)
    ops: list[GeneralPrefabOp] = []
    blocks = (
        (labels.get("music_clear", ""), -5.0, (10.0, -2.0, 870.0, 54.0), "liveClear", 23.0, 123.5, 80.5, 126.5),
        (labels.get("music_full_combo", ""), 0.0, (10.0, 180.0, 870.0, 236.0), "fullCombo", 205.0, 303.0, 260.0, 306.0),
    )
    for label, spacing, label_rect, key, top, dot_y, append_top, append_count_top in blocks:
        ops.append(
            GeneralSpriteOp("bg_base_r16_wh", label_rect, tint=GENERAL_LABEL_TINT, sliced_border=(21, 21, 21, 21))
        )
        ops.extend(
            _tmp_text_ops(
                metrics,
                label_rect,
                label,
                size=32,
                font=GENERAL_FONT_EB,
                fill=GENERAL_WHITE,
                char_spacing=spacing,
                wrap=True,
            )
        )
        ops.extend(
            _difficulty_row_ops(
                metrics,
                counts,
                key,
                top=top,
                dot_center_y=dot_y,
                append_tag_top=append_top,
                append_count_top=append_count_top,
            )
        )
    return ops


def _tab_group_ops(
    metrics: GeneralTextMetrics,
    rect: Rect,
    labels: tuple[str, ...],
    selected: int = 0,
) -> list[GeneralPrefabOp]:
    """UIPartsTabGroup.Setup(selected): equal cells over a round base.

    The selected cell shows its Select image and base_dbl text; the others use base_wh text.
    ApplyLineVisibility gives a cell its right-edge Line only when another cell follows it and
    neither it nor the next cell is the selected one.
    """

    left, top, right, bottom = rect
    cell_w = (right - left) / len(labels)
    center_y = (top + bottom) / 2.0
    ops: list[GeneralPrefabOp] = [
        GeneralSpriteOp("bg_base_round_h56_wh", rect, tint=GENERAL_TAB_BASE_TINT, sliced_border=(33, 0, 33, 0))
    ]
    for index, label in enumerate(labels):
        cell_left = left + index * cell_w
        cell = (cell_left, top, cell_left + cell_w, bottom)
        is_selected = index == selected
        if is_selected:
            ops.append(
                GeneralSpriteOp(
                    "bg_base_round_h56_wh", cell, tint=GENERAL_TAB_SELECT_TINT, sliced_border=(33, 0, 33, 0)
                )
            )
        ops.extend(
            _tmp_text_ops(
                metrics,
                cell,
                label,
                size=28,
                font=GENERAL_FONT_EB,
                fill=GENERAL_TEXT_COLOR if is_selected else GENERAL_WHITE,
            )
        )
        shows_line = index + 1 < len(labels) and not is_selected and index + 1 != selected
        if shows_line:
            edge = cell[2]
            ops.append(
                GeneralSpriteOp(
                    "bg_base_wh", (edge - 2.0, center_y - 16.0, edge + 2.0, center_y + 16.0), tint=GENERAL_LINE_TINT
                )
            )
    return ops


def _music_clear_select_tab_info_ops(
    profile_context: Mapping[str, Any],
    labels: Mapping[str, str],
    metrics: GeneralTextMetrics,
) -> list[GeneralPrefabOp]:
    """MusicClearSelectTabInfo (880x238): tab 0 (Clear) selected, so the strip shows liveClear."""

    ops = _tab_group_ops(
        metrics,
        (26.0, 40.0, 854.0, 97.25),
        (labels.get("music_clear", ""), labels.get("music_full_combo", ""), labels.get("music_ap", "AP")),
    )
    ops.extend(
        _difficulty_row_ops(
            metrics,
            _music_clear_count_map(profile_context),
            "liveClear",
            top=65.5,
            dot_center_y=163.5,
            append_tag_top=120.5,
            append_count_top=166.5,
        )
    )
    return ops


def _character_rank_map(profile_context: Mapping[str, Any]) -> dict[int, int]:
    result: dict[int, int] = {}
    for row in profile_context.get("userCharacters", []) or []:
        if isinstance(row, dict):
            character_id = int(row.get("characterId", 0) or 0)
            if character_id:
                result[character_id] = int(row.get("characterRank", 0) or 0)
    return result


def _character_rank_cell_ops(
    metrics: GeneralTextMetrics,
    center: tuple[float, float],
    character_id: int,
    rank: int,
    asset_paths: Mapping[str, AssetPath | None],
) -> list[GeneralPrefabOp]:
    center_x, center_y = center
    tint = (0.266667, 0.866667, 1.0, 1.0)
    return [
        GeneralSpriteOp(
            "bg_base_round_h64_wh",
            (center_x - 82.5, center_y - 22.5, center_x + 97.5, center_y + 42.5),
            tint=tint,
            sliced_border=(37, 0, 37, 0),
            resource_policy="optional",
        ),
        GeneralSpriteOp(
            "bg_base_circle_h96_wh",
            (center_x - 97.5, center_y - 42.0, center_x - 13.5, center_y + 42.0),
            tint=tint,
            resource_policy="optional",
        ),
        GeneralAssetImageOp(
            f"character_rank_icon:{character_id}",
            asset_paths.get(f"character_rank_icon:{character_id}"),
            (center_x - 93.5, center_y - 38.0, center_x - 17.5, center_y + 38.0),
            resource_policy="optional",
        ),
        *_tmp_text_ops(
            metrics,
            (center_x - 39.0, center_y - 13.5, center_x + 93.0, center_y + 35.5),
            str(rank),
            size=32,
            fill=GENERAL_TEXT_COLOR,
            wrap=True,
        ),
    ]


def _character_rank_cells_ops(
    metrics: GeneralTextMetrics,
    profile_context: Mapping[str, Any],
    asset_paths: Mapping[str, AssetPath | None],
    *,
    scroll: bool,
) -> list[GeneralPrefabOp]:
    ranks = _character_rank_map(profile_context)
    viewport_left = CHARACTER_RANK_SCROLL_VIEWPORT[0]
    ops: list[GeneralPrefabOp] = []
    for index, (_nickname, character_id) in enumerate(CHARA_LIST):
        if character_id is None:
            continue
        column = index % 4
        row = index // 4
        center_x = CHARACTER_RANK_CELL_CENTER_X[column] - (viewport_left if scroll else 0.0)
        first_center_y = CHARACTER_RANK_SCROLL_FIRST_CENTER_Y if scroll else CHARACTER_RANK_NON_SCROLL_FIRST_CENTER_Y
        center_y = first_center_y + row * CHARACTER_RANK_ROW_STEP
        ops.extend(
            _character_rank_cell_ops(
                metrics, (center_x, center_y), character_id, ranks.get(character_id, 0), asset_paths
            )
        )
    return ops


def _vertical_scrollbar_ops(track: Rect, size: float) -> list[GeneralPrefabOp]:
    """Scrollbar at value 1 (top): SlidingArea inset 10, handle sizeDelta (2, 20)."""

    left, top, right, bottom = track
    handle_height = max(0.0, min(1.0, size)) * (bottom - top - 20.0) + 20.0
    return [
        GeneralSpriteOp(
            "bg_base_round_vertical_h6_wh",
            track,
            tint=(0.333333, 0.333333, 0.466667, 0.2),
            sliced_border=(0, 5, 0, 5),
            resource_policy="optional",
        ),
        GeneralSpriteOp(
            "bg_base_round_vertical_h8_wh",
            (left - 1.0, top, right + 1.0, top + handle_height),
            tint=(0.333333, 0.333333, 0.466667, 1.0),
            sliced_border=(0, 6, 0, 6),
            resource_policy="optional",
        ),
    ]


def _character_rank_and_challenge_stage_ops(
    profile_context: Mapping[str, Any],
    labels: Mapping[str, str],
    metrics: GeneralTextMetrics,
    asset_paths: Mapping[str, AssetPath | None],
    *,
    scroll: bool,
) -> list[GeneralPrefabOp]:
    tabs = (labels.get("character_rank_tab", ""), labels.get("challenge_stage_tab", ""))
    tab_rect = (40.0, 23.5, 868.0, 80.5) if scroll else (74.0, 24.0, 834.0, 81.0)
    ops = _tab_group_ops(metrics, tab_rect, tabs)
    cells = _character_rank_cells_ops(metrics, profile_context, asset_paths, scroll=scroll)
    if not scroll:
        ops.extend(cells)
        return ops

    viewport_left, viewport_top, viewport_right, viewport_bottom = CHARACTER_RANK_SCROLL_VIEWPORT
    ops.append(
        GeneralViewportOp(
            offset=(viewport_left, viewport_top),
            viewport_size=(round(viewport_right - viewport_left), round(viewport_bottom - viewport_top)),
            content_size=CHARACTER_RANK_SCROLL_CONTENT_SIZE,
            children=tuple(cells),
        )
    )
    ops.extend(_vertical_scrollbar_ops((885.0, 104.0, 891.0, 524.0), CHARACTER_RANK_SCROLLBAR_SIZE))
    return ops


def story_favorite_key(story: Mapping[str, Any]) -> str:
    """Stable cloud-resource key used by both custom-profile render backends."""

    return f"{story.get('storyType', '')}:{story.get('storyId', '')}"


def story_favorite_asset_key(story: Mapping[str, Any]) -> str:
    """Display-list dependency key for one resolved story banner."""

    return f"story_favorite:{story_favorite_key(story)}"


def ordered_story_favorites(stories: list[Any]) -> list[dict[str, Any]]:
    """Preserve the service's historical share-slot ordering and invalid-row filtering."""

    items = [story for story in stories if isinstance(story, dict)]
    return sorted(items, key=lambda story: int(story.get("shareNo", story.get("share_no", 9999)) or 9999))


def story_favorite_title(
    story: Mapping[str, Any],
    story_resources: Mapping[str, Mapping[str, Any]],
) -> str:
    resource = story_resources.get(story_favorite_key(story)) or {}
    title = str(resource.get("title", "") or story.get("comment", "") or "").strip()
    if title:
        return title
    return f"{story.get('storyType', '')} #{story.get('storyId', '')}".strip()


def _story_favorite_ops(
    size: tuple[float, float],
    profile_context: Mapping[str, Any],
    labels: Mapping[str, str],
    metrics: GeneralTextMetrics,
    palette: GeneralPrefabPalette,
    asset_paths: Mapping[str, AssetPath | None],
    story_resources: Mapping[str, Mapping[str, Any]],
) -> list[GeneralPrefabOp] | None:
    """StoryFavorite (908.8x812.9): header line, then a 2-column ListView of banners.

    Each StoryFavoriteListCell is only its banner RawImage stretched to 403x172. The ListView
    (padding L15 T8, spacing 24) places cells at x 40 / 467 and y 99.95 + 196 * row inside the
    RectMask2D viewport (25, 66.95)-(883.8, 812.95); the auto-hide scrollbar appears once the
    content is taller than the 696 px viewport.
    """

    stories = profile_context.get("userStoryFavorites") or []
    if not isinstance(stories, list):
        return None

    ops: list[GeneralPrefabOp] = [
        *_tmp_text_ops(
            metrics,
            (47.0, 10.0, 547.0, 66.0),
            labels.get("story_favorite_title", ""),
            size=32,
            align="L",
            font=GENERAL_FONT_EB,
            fill=GENERAL_TEXT_COLOR,
            wrap=True,
        ),
        GeneralSpriteOp(
            "bg_base_wh", (40.0, 64.0, 868.8, 68.0), tint=palette.total_line_tint, resource_policy="optional"
        ),
    ]
    if not stories:
        ops.extend(
            _tmp_text_ops(
                metrics,
                (0.0, 0.0, float(size[0]), float(size[1])),
                labels.get("not_set", ""),
                size=24,
                fill=GENERAL_TEXT_COLOR,
            )
        )
        return ops

    clip_left, clip_top, clip_right, clip_bottom = STORY_FAVORITE_CLIP
    stories_in_order = ordered_story_favorites(stories)
    children: list[GeneralPrefabOp] = []
    for index, story in enumerate(stories_in_order):
        column = index % 2
        row = index // 2
        left = STORY_FAVORITE_CELL_X[column] - clip_left
        top = STORY_FAVORITE_FIRST_Y + row * STORY_FAVORITE_ROW_STEP - clip_top
        rect = (left, top, left + STORY_FAVORITE_CELL_SIZE[0], top + STORY_FAVORITE_CELL_SIZE[1])
        asset_key = story_favorite_asset_key(story)
        banner_path = asset_paths.get(asset_key)
        if banner_path is not None:
            # StoryFavoriteListCell: the banner RawImage stretched over the whole cell.
            children.append(
                GeneralAssetImageOp(asset_key, banner_path, rect, sampling="bilinear", resource_policy="required")
            )
            continue
        # No banner resolved (the game always has one): a neutral plate with the story title.
        children.append(_input_base(rect, palette))
        children.extend(
            _tmp_text_ops(
                metrics,
                (rect[0] + 18.0, rect[1] + 12.0, rect[2] - 18.0, rect[3] - 12.0),
                story_favorite_title(story, story_resources),
                size=24,
                fill=GENERAL_TEXT_COLOR,
                wrap=True,
                autosize=(13.0, 24.0),
            )
        )
    rows = (len(stories_in_order) + 1) // 2
    viewport_size = (math.ceil(clip_right - clip_left), math.ceil(clip_bottom - clip_top))
    content_height = max(
        viewport_size[1], math.ceil(STORY_FAVORITE_FIRST_Y - clip_top + rows * STORY_FAVORITE_ROW_STEP)
    )
    ops.append(
        GeneralViewportOp(
            offset=(clip_left, clip_top),
            viewport_size=viewport_size,
            content_size=(viewport_size[0], content_height),
            children=tuple(children),
        )
    )
    list_content = 8.0 + rows * STORY_FAVORITE_ROW_STEP - 24.0 - 60.0
    if list_content > STORY_FAVORITE_VIEWPORT_H:
        ops.extend(_vertical_scrollbar_ops((885.8, 91.95, 891.8, 787.95), STORY_FAVORITE_VIEWPORT_H / list_content))
    return ops


def build_general_prefab_display_list(
    file_name: str,
    *,
    size: tuple[float, float],
    profile_context: Mapping[str, Any],
    labels: Mapping[str, str],
    metrics: GeneralTextMetrics,
    palette: GeneralPrefabPalette,
    asset_paths: Mapping[str, AssetPath | None] | None = None,
    music_difficulties: tuple[tuple[str, str, Color], ...] = (),
    story_favorite_resources: Mapping[str, Mapping[str, Any]] | None = None,
    total_power_limit: int | None = None,
) -> GeneralPrefabDisplayList | None:
    """Build one supported GeneralContentView display list (JP 7.1.0 prefab geometry).

    Unsupported prefabs raise ``ValueError`` rather than returning a partial list. ``None`` is
    only returned for a malformed story-favorite list. ``music_difficulties`` is accepted for
    compatibility; the difficulty tags come from the prefab.
    """

    del music_difficulties
    asset_paths = asset_paths or {}
    story_favorite_resources = story_favorite_resources or {}
    builders = {
        "X": lambda: _x_ops(profile_context, labels, metrics, palette),
        "EditUserName": lambda: _edit_user_name_ops(size, profile_context, metrics, palette),
        "Comment": lambda: _comment_ops(profile_context, labels, metrics, palette),
        "TotalPower": lambda: _total_power_ops(profile_context, labels, metrics, palette, total_power_limit),
        "MultiLive": lambda: _multi_live_ops(profile_context, labels, metrics),
        "ChallengeLive": lambda: _challenge_live_ops(profile_context, labels, metrics, asset_paths),
        "CharacterRankAndChallengeStage": lambda: _character_rank_and_challenge_stage_ops(
            profile_context, labels, metrics, asset_paths, scroll=False
        ),
        "CharacterRankAndChallengeStageScroll": lambda: _character_rank_and_challenge_stage_ops(
            profile_context, labels, metrics, asset_paths, scroll=True
        ),
        "MusicClearInfo": lambda: _music_clear_info_ops(profile_context, labels, metrics),
        "MusicClearSelectTabInfo": lambda: _music_clear_select_tab_info_ops(profile_context, labels, metrics),
        "StoryFavorite": lambda: _story_favorite_ops(
            size,
            profile_context,
            labels,
            metrics,
            palette,
            asset_paths,
            story_favorite_resources,
        ),
    }
    builder = builders.get(file_name)
    if builder is None:
        raise ValueError(f"unsupported shared GeneralContentView prefab: {file_name}")
    ops = builder()
    if ops is None:
        return None
    return GeneralPrefabDisplayList(file_name, size, tuple(ops))


def __getattr__(name):
    # Keep legacy imports working without loading Pillow for display-list consumers.
    if name in ("PillowAssetLoader", "PillowFontFactory", "PillowGeneralPrefabAdapter", "PillowSpritePaster"):
        from importlib import import_module

        return getattr(import_module(".pillow_general_prefab", __package__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
