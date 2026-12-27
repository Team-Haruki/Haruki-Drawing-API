"""TMP 3.0.6 line alignment for custom-profile text (TMPro_UGUI_Private.GenerateTextMesh).

Phase I keeps, per line, the alignment (``m_lineJustification`` of its last character that is not
LF / VT / CR), the tag margins and width of its last visible character (``widthOfTextArea``), the
pen position after the last visible character (``maxAdvance``) and the space / control character
counts. Phase II then moves every character by ``justificationOffset``: one offset per line for
left, center, right and geometry, and a growing offset per character for justified and flush lines.

The text box of a custom-profile text has word wrapping off, so lines only end at line breaks.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import unicodedata

from src.sekai.profile.custom_profile.svg import TextStyle, tmp_text_width

# TMP_Text.m_wordWrappingRatios (not changed by the text prefab).
TMP_WORD_WRAPPING_RATIO = 0.4
TMP_ALIGNMENTS = frozenset({"left", "center", "right", "justified", "flush", "geometry"})


def csharp_is_white_space(char: str) -> bool:
    """System.Char.IsWhiteSpace for one UTF-16 unit (TMP tests ``charCode <= 0xFFFF`` first)."""

    if ord(char) > 0xFFFF:
        return False
    if char in " \t\n\x0b\x0c\r\x85\xa0":
        return True
    return unicodedata.category(char) in {"Zs", "Zl", "Zp"}


def csharp_is_separator(char: str) -> bool:
    return ord(char) <= 0xFFFF and unicodedata.category(char) in {"Zs", "Zl", "Zp"}


def csharp_is_control(char: str) -> bool:
    return ord(char) <= 0xFFFF and unicodedata.category(char) == "Cc"


def tmp_visible_branch(char: str) -> bool:
    """GenerateTextMesh's "Handle Visible Characters" test (tabs included, sprites not used here)."""

    code = ord(char)
    return code == 9 or (not csharp_is_white_space(char) and code not in {0x200B, 0xAD, 0x03})


@dataclass(frozen=True)
class AlignCharacter:
    """What the alignment pass needs from one TMP character (pen sentinels are not characters)."""

    index: int
    char: str
    line: int
    x_advance: float
    bottom_left_x: float
    top_right_x: float
    style: TextStyle


@dataclass(frozen=True)
class AlignLine:
    alignment: str | None
    margin_left: float
    margin_right: float
    width: float
    max_advance: float
    space_count: int
    control_count: int
    visible_count: int
    first_index: int
    last_index: int
    last_char: str
    last_visible: bool
    extents_min_x: float
    extents_max_x: float


def resolve_margin(style: TextStyle, margin_width: float) -> tuple[float, float]:
    margin_left = getattr(style, "margin_left", None)
    margin_right = getattr(style, "margin_right", None)
    left = margin_left.resolve(margin_width) if margin_left is not None else 0.0
    right = margin_right.resolve(margin_width) if margin_right is not None else 0.0
    return left, right


def width_of_text_area(style: TextStyle, margin_width: float) -> float:
    left, right = resolve_margin(style, margin_width)
    area = margin_width + 0.0001 - left - right
    width = tmp_text_width(getattr(style, "text_width", None), getattr(style, "text_width_percent", None), margin_width)
    return min(area, width) if width is not None else area


def tmp_line_alignment_infos(
    characters: Sequence[AlignCharacter],
    line_count: int,
    base_alignment: str,
    margin_width: float,
    max_advance_offset: Callable[[TextStyle], float],
) -> list[AlignLine]:
    """Phase I line bookkeeping. ``characters`` are in text order and carry TMP's line numbers.

    ``max_advance_offset(style)`` is ``(normalSpacingOffset + boldSpacing) * currentEmScale - cSpacing``
    for the style in effect at the end of the line.
    """

    by_line: list[list[AlignCharacter]] = [[] for _ in range(line_count)]
    for character in characters:
        if 0 <= character.line < line_count:
            by_line[character.line].append(character)

    infos: list[AlignLine] = []
    area = margin_width + 0.0001
    for line_chars in by_line:
        if not line_chars:
            infos.append(AlignLine(base_alignment, 0.0, 0.0, area, 0.0, 0, 0, 0, -1, -1, "", False, 0.0, 0.0))
            continue
        alignment: str | None = None
        margin_left = margin_right = 0.0
        space_count = control_count = visible_count = 0
        first_visible: AlignCharacter | None = None
        last_visible: AlignCharacter | None = None  # m_lastVisibleCharacterOfLine (tabs included)
        last_visible_drawn = False
        for character in line_chars:
            code = ord(character.char)
            if tmp_visible_branch(character.char):
                area = width_of_text_area(character.style, margin_width)
                if code == 9:
                    last_visible = character
                    last_visible_drawn = False
                    space_count += 1
                else:
                    visible_count += 1
                    last_visible = character
                    last_visible_drawn = True
                    if first_visible is None:
                        first_visible = character
                    margin_left, margin_right = resolve_margin(character.style, margin_width)
            else:
                is_space = code in {10, 11, 0xA0, 0x2007, 0x2028, 0x2029} or csharp_is_separator(character.char)
                if is_space and code not in {0xAD, 0x200B, 0x2060}:
                    space_count += 1
                if code == 0xA0:
                    control_count += 1
            if code not in {10, 11, 13}:
                alignment = getattr(character.style, "justify", None) or base_alignment
        last = line_chars[-1]
        if len(line_chars) == 1:
            alignment = getattr(last.style, "justify", None) or base_alignment
        anchor = last_visible if last_visible is not None else last
        if last_visible is not None and last_visible_drawn:
            max_advance = anchor.x_advance - max_advance_offset(last.style)
        else:
            max_advance = last.x_advance - max_advance_offset(last.style)
        extents_from = first_visible if first_visible is not None else line_chars[0]
        extents_to = last_visible if last_visible is not None else line_chars[0]
        infos.append(
            AlignLine(
                alignment=alignment,
                margin_left=margin_left,
                margin_right=margin_right,
                width=area,
                max_advance=max_advance,
                space_count=space_count,
                control_count=control_count,
                visible_count=visible_count,
                first_index=line_chars[0].index,
                last_index=last.index,
                last_char=last.char,
                last_visible=tmp_visible_branch(last.char) and ord(last.char) != 9,
                extents_min_x=extents_from.bottom_left_x,
                extents_max_x=extents_to.top_right_x,
            )
        )
    return infos


def tmp_justification_offsets(
    characters: Sequence[AlignCharacter],
    lines: Sequence[AlignLine],
    *,
    wrapping_ratio: float = TMP_WORD_WRAPPING_RATIO,
) -> list[float]:
    """Phase II ``justificationOffset.x`` for every character, in the order of ``characters``."""

    offsets: list[float] = []
    offset = 0.0
    last_line = 0
    is_first_separator = False
    final_line = len(lines) - 1
    for position, character in enumerate(characters):
        line_number = character.line
        info = lines[line_number]
        alignment = info.alignment
        code = ord(character.char)
        if alignment == "left":
            offset = info.margin_left
        elif alignment == "center":
            offset = info.margin_left + info.width / 2 - info.max_advance / 2
        elif alignment == "geometry":
            offset = info.margin_left + info.width / 2 - (info.extents_min_x + info.extents_max_x) / 2
        elif alignment == "right":
            offset = info.margin_left + info.width - info.max_advance
        elif alignment in {"justified", "flush"} and code not in {0x0A, 0xAD, 0x200B, 0x2060, 0x03}:
            justify = (
                (not csharp_is_control(info.last_char) and line_number < final_line)
                or alignment == "flush"
                or info.max_advance > info.width
            )
            if justify:
                if line_number != last_line or position == 0:
                    offset = info.margin_left
                    is_first_separator = csharp_is_separator(character.char)
                else:
                    gap = info.width - info.max_advance
                    visible_count = info.visible_count - 1 + info.control_count
                    spaces = (info.space_count if info.last_visible else info.space_count - 1) - info.control_count
                    if is_first_separator:
                        spaces -= 1
                        visible_count += 1
                    ratio = wrapping_ratio if spaces > 0 else 1.0
                    if spaces < 1:
                        spaces = 1
                    if code != 0xA0 and (code == 9 or csharp_is_separator(character.char)):
                        offset += gap * (1 - ratio) / spaces
                    else:
                        # C# float division: a zero visible count gives an infinite offset there too.
                        offset += gap * ratio / visible_count if visible_count else float("inf") * gap
            else:
                offset = info.margin_left
        offsets.append(offset)
        last_line = line_number
    return offsets
