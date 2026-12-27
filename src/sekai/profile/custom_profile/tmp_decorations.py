"""Underline, strikethrough and highlight geometry, ported from TMP 3.0.6.

TextMeshProUGUI.GenerateTextMesh builds these after the characters (Phase II, the
"Underline", "Strikethrough" and "Text Highlighting" regions): one pass over the laid-out
characters decides where each decoration starts and ends, then DrawUnderlineMesh /
DrawTextHighlight add quads cut from the primary font asset's underline glyph ('_').

This module is the pass only. It works on plain per-character facts in one coordinate frame
(x along the line, y up) and returns the decorations in the same frame; the renderer turns them
into SDF fields.
"""

from __future__ import annotations

from dataclasses import dataclass
import unicodedata

RGBA = tuple[int, int, int, int]
Padding = tuple[float, float, float, float]  # left, right, top, bottom

_LARGE_POSITIVE = 32767.0
_LARGE_NEGATIVE = -32767.0
_LINE_BREAKS = {"\n", "\x0b", "\r"}


@dataclass(frozen=True)
class DecorationCharacter:
    """What TMP's decoration pass reads from TMP_CharacterInfo."""

    char: str
    line: int
    underline: bool
    underline_color: RGBA
    strike: bool
    strike_color: RGBA
    highlight: tuple[RGBA, Padding] | None
    scale: float  # characterInfo.scale (currentElementScale)
    point_size: float  # characterInfo.pointSize
    left: float  # bottomLeft.x
    right: float  # topRight.x
    baseline: float  # baseLine
    ascender: float
    descender: float
    font_key: str  # identity of characterInfo.fontAsset
    strikethrough_offset: float  # that font asset's faceInfo.strikethroughOffset


@dataclass(frozen=True)
class LineDecoration:
    """One DrawUnderlineMesh call: an underline or a strikethrough segment."""

    kind: str  # "underline" or "strike"
    line: int
    start_x: float
    end_x: float
    y: float  # min(start.y, end.y): the top of the bar before padding
    start_scale: float
    end_scale: float
    max_scale: float
    sdf_scale: float
    color: RGBA
    order: int  # character index whose pass emitted it


@dataclass(frozen=True)
class HighlightDecoration:
    """One DrawTextHighlight call."""

    line: int
    x0: float
    y0: float
    x1: float
    y1: float
    color: RGBA
    order: int


def _is_white_space(char: str) -> bool:
    return char.isspace()


def _is_separator(char: str) -> bool:
    return unicodedata.category(char) in {"Zs", "Zl", "Zp"}


def tmp_decorations(
    characters: list[DecorationCharacter],
    visible: list[bool],
    line_last_index: dict[int, int],
    line_last_visible_index: dict[int, int],
    underline_offset: float,
) -> list[LineDecoration | HighlightDecoration]:
    """Run the Phase II decoration pass over ``characters`` (in layout order).

    ``visible[i]`` is TMP's isVisible. ``line_last_index`` / ``line_last_visible_index`` map a
    line to lineInfo.lastCharacterIndex / lastVisibleCharacterIndex (indices into
    ``characters``). ``underline_offset`` is the primary font asset's faceInfo.underlineOffset.
    """

    out: list[LineDecoration | HighlightDecoration] = []
    count = len(characters)

    begin_underline = False
    underline_start_x = 0.0
    underline_start_y = 0.0
    underline_start_scale = 0.0
    underline_max_scale = 0.0
    underline_baseline = _LARGE_POSITIVE
    underline_sdf = 0.0
    underline_color: RGBA = (255, 255, 255, 255)

    begin_strike = False
    strike_start_x = 0.0
    strike_start_y = 0.0
    strike_point_size = 0.0
    strike_scale = 0.0
    strike_baseline = 0.0
    strike_color: RGBA = (255, 255, 255, 255)

    begin_highlight = False
    highlight_start = [_LARGE_POSITIVE, _LARGE_POSITIVE]
    highlight_end = [_LARGE_NEGATIVE, _LARGE_NEGATIVE]
    highlight_state: tuple[RGBA, Padding] = ((255, 255, 0, 64), (0.0, 0.0, 0.0, 0.0))

    def emit_line(kind, end_x, end_y, start_x, start_y, start_scale, end_scale, max_scale, sdf, color, line, i):
        if count == 0:
            return
        out.append(
            LineDecoration(
                kind=kind,
                line=line,
                start_x=start_x,
                end_x=end_x,
                y=min(start_y, end_y),
                start_scale=start_scale,
                end_scale=end_scale,
                max_scale=max_scale,
                sdf_scale=sdf,
                color=color,
                order=i,
            )
        )

    def emit_highlight(line, i):
        out.append(
            HighlightDecoration(
                line=line,
                x0=highlight_start[0],
                y0=highlight_start[1],
                x1=highlight_end[0],
                y1=highlight_end[1],
                color=highlight_state[0],
                order=i,
            )
        )

    for i, ch in enumerate(characters):
        c = ch.char
        line = ch.line
        last_index = line_last_index.get(line, i)
        last_visible = line_last_visible_index.get(line, 0)
        is_ws = _is_white_space(c) or c == "\u200b"

        # Underline
        if ch.underline:
            if not is_ws:
                underline_max_scale = max(underline_max_scale, ch.scale)
                underline_sdf = max(underline_sdf, abs(ch.scale))
                underline_baseline = min(underline_baseline, ch.baseline + underline_offset * underline_max_scale)
            if not begin_underline and i <= last_visible and c not in _LINE_BREAKS:
                if not (i == last_visible and _is_separator(c)):
                    begin_underline = True
                    underline_start_scale = ch.scale
                    if underline_max_scale == 0:
                        underline_max_scale = underline_start_scale
                        underline_sdf = abs(ch.scale)
                    underline_start_x = ch.left
                    underline_start_y = underline_baseline
                    underline_color = ch.underline_color
            ended = None
            if begin_underline and count == 1:
                ended = (ch.right, ch.scale)
            elif begin_underline and (i == last_index or i >= last_visible):
                if is_ws:
                    ref = characters[last_visible]
                    ended = (ref.right, ref.scale)
                else:
                    ended = (ch.right, ch.scale)
            elif begin_underline and i < count - 1 and underline_color != characters[i + 1].underline_color:
                ended = (ch.right, ch.scale)
            if ended is not None:
                begin_underline = False
                emit_line(
                    "underline",
                    ended[0],
                    underline_baseline,
                    underline_start_x,
                    underline_start_y,
                    underline_start_scale,
                    ended[1],
                    underline_max_scale,
                    underline_sdf,
                    underline_color,
                    line,
                    i,
                )
                underline_max_scale = 0.0
                underline_sdf = 0.0
                underline_baseline = _LARGE_POSITIVE
        elif begin_underline:
            begin_underline = False
            prev = characters[i - 1]
            emit_line(
                "underline",
                prev.right,
                underline_baseline,
                underline_start_x,
                underline_start_y,
                underline_start_scale,
                prev.scale,
                underline_max_scale,
                underline_sdf,
                underline_color,
                prev.line,
                i,
            )
            underline_max_scale = 0.0
            underline_sdf = 0.0
            underline_baseline = _LARGE_POSITIVE

        # Strikethrough (offset from the current character's own font asset)
        offset = ch.strikethrough_offset
        if ch.strike:
            if not begin_strike and i <= last_visible and c not in _LINE_BREAKS:
                if not (i == last_visible and _is_separator(c)):
                    begin_strike = True
                    strike_point_size = ch.point_size
                    strike_scale = ch.scale
                    strike_start_x = ch.left
                    strike_start_y = ch.baseline + offset * strike_scale
                    strike_color = ch.strike_color
                    strike_baseline = ch.baseline
            ended_strike = None
            nxt = characters[i + 1] if i + 1 < count else None
            if begin_strike and count == 1:
                ended_strike = (ch.right, ch.baseline + offset * strike_scale)
            elif begin_strike and i == last_index:
                ref = characters[last_visible] if is_ws else ch
                ended_strike = (ref.right, ref.baseline + offset * strike_scale)
            elif begin_strike and (
                nxt is None or nxt.point_size != strike_point_size or abs(nxt.baseline - strike_baseline) > 1.0e-5
            ):
                ref = characters[last_visible] if i > last_visible else ch
                ended_strike = (ref.right, ref.baseline + offset * strike_scale)
            elif begin_strike and nxt is not None and ch.font_key != nxt.font_key:
                ended_strike = (ch.right, ch.baseline + offset * strike_scale)
            if ended_strike is not None:
                begin_strike = False
                emit_line(
                    "strike",
                    ended_strike[0],
                    ended_strike[1],
                    strike_start_x,
                    strike_start_y,
                    strike_scale,
                    strike_scale,
                    strike_scale,
                    abs(strike_scale),
                    strike_color,
                    line,
                    i,
                )
        elif begin_strike:
            begin_strike = False
            prev = characters[i - 1]
            emit_line(
                "strike",
                prev.right,
                prev.baseline + offset * strike_scale,
                strike_start_x,
                strike_start_y,
                strike_scale,
                strike_scale,
                strike_scale,
                abs(strike_scale),
                strike_color,
                prev.line,
                i,
            )

        # Highlight
        if ch.highlight is not None:
            if not begin_highlight and i <= last_visible and c not in _LINE_BREAKS:
                if not (i == last_visible and _is_separator(c)):
                    begin_highlight = True
                    highlight_start = [_LARGE_POSITIVE, _LARGE_POSITIVE]
                    highlight_end = [_LARGE_NEGATIVE, _LARGE_NEGATIVE]
                    highlight_state = ch.highlight
            if begin_highlight:
                state = ch.highlight
                transition = False
                if highlight_state != state:
                    highlight_end[0] = (highlight_end[0] - highlight_state[1][1] + ch.left) / 2
                    highlight_start[1] = min(highlight_start[1], ch.descender)
                    highlight_end[1] = max(highlight_end[1], ch.ascender)
                    emit_highlight(line, i)
                    begin_highlight = True
                    highlight_start = [highlight_end[0], ch.descender - state[1][3]]
                    highlight_end = [ch.right + state[1][1], ch.ascender + state[1][2]]
                    highlight_state = state
                    transition = True
                if not transition:
                    pad = highlight_state[1]
                    highlight_start[0] = min(highlight_start[0], ch.left - pad[0])
                    highlight_start[1] = min(highlight_start[1], ch.descender - pad[3])
                    highlight_end[0] = max(highlight_end[0], ch.right + pad[1])
                    highlight_end[1] = max(highlight_end[1], ch.ascender + pad[2])
            if begin_highlight and (count == 1 or i == last_index or i >= last_visible):
                begin_highlight = False
                emit_highlight(line, i)
        elif begin_highlight:
            begin_highlight = False
            emit_highlight(characters[i - 1].line, i)

    return out
