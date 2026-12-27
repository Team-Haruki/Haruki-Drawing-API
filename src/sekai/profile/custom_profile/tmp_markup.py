"""TextMeshPro 3.0.6 rich-text front end, ported for custom-profile text.

The game (client 7.1.0, Unity 2022.3.62f2) assigns ``TextData.text`` through ``TMP_Text.text`` on a
``TextMeshProUGUI`` with rich text and control-character parsing enabled. Two TMP passes decide which
characters and tags reach layout; both are reproduced here exactly:

* ``PopulateTextProcessingArray`` (``preprocess_tmp_text``): truncates at U+0000 and replaces
  ``<br>``, ``<nbsp>``, ``<zwsp>``, ``<style=...>`` and ``</style>`` inline. These five tags are matched
  case-insensitively by their first 16 characters and are replaced before any other parsing, also inside
  ``<noparse>``. Backslash escapes are not parsed: ``TMP_Text.text`` uses ``TextInputSources.TextString``.
* ``ValidateHtmlTag`` (``tokenize_tmp_tag``): the lexer that splits a tag into its character buffer and
  attributes. Tag names are case-sensitive; the dispatcher accepts only the spellings TMP has hash cases for.

``convert_tmp_float`` is ``TMP_Text.ConvertToFloat`` (in double rather than float32 precision): non-digit
characters are skipped, ``None`` stands for TMP's ``Int16.MinValue`` rejection (no value, or a value above
32767).

The style sheet is the game's ``Resources/Style Sheets/Default Style Sheet`` referenced by
``Resources/TMP Settings`` (7.1.0).
"""

from __future__ import annotations

from dataclasses import dataclass, field

TMP_TAG_BUFFER_LENGTH = 128
TMP_MAX_ATTRIBUTES = 8

VALUE_NONE = 0
VALUE_NUMERIC = 1
VALUE_COLOR = 2
VALUE_STRING = 3

UNIT_PIXELS = 0
UNIT_FONT_UNITS = 1
UNIT_PERCENTAGE = 2

# Game style sheet (name -> opening, closing definition).
TMP_GAME_STYLE_SHEET: dict[str, tuple[str, str]] = {
    "H1": ("<size=2em><b><#40ff80>*", "*</size></b></color>"),
    "Quote": ("<i><size=75%><margin=10%>", "</i></size></width></margin>"),
    "Link": ('<u><#40a0ff><link="ID_01">', "</u></color></link>"),
    "Title": ("<size=125%><b><align=center>", "</size></b></align>"),
    "H2": ("<size=1.5em><b><#4080FF>", "</size></b></color>"),
    "H3": ("<size=1.17em><b><#FF8040>", "</size></b></color>"),
    "C1": ("<color=#ffff40>", "</color>"),
    "C2": ("<color=#ff40FF><size=125%>", "</color></size>"),
    "C3": ("<color=#80A0FF><b>", "</color></b>"),
    "Normal": ("", ""),
}


def _int32(value: int) -> int:
    value &= 0xFFFFFFFF
    return value - (1 << 32) if value & 0x80000000 else value


def _upper_ascii(code: int) -> int:
    return code - 32 if 97 <= code <= 122 else code


def tmp_style_hash(name: str) -> int:
    """TMP_TextParsingUtilities style hash: case-insensitive, quotes skipped."""
    value = 0
    for char in name:
        if char == '"':
            continue
        value = _int32(((value << 5) + value) ^ _upper_ascii(ord(char)))
    return value


_STYLES_BY_HASH = {tmp_style_hash(name): definition for name, definition in TMP_GAME_STYLE_SHEET.items()}


def _inline_markup_name(text: str, index: int) -> str:
    """GetMarkupTagHashCode: upper-cased characters up to '>', '=' or ' ', at most 16 of them."""
    out: list[str] = []
    end = min(len(text), index + 16)
    while index < end:
        char = text[index]
        if char in ">= ":
            break
        out.append(chr(_upper_ascii(ord(char))))
        index += 1
    return "".join(out)


@dataclass
class _StyleState:
    stack: list[int] = field(default_factory=list)


def _replace_style_definition(definition: str, out: list[str], state: _StyleState, depth: int) -> None:
    """Insert a style definition, expanding nested inline tags like ReplaceOpening/ClosingStyleTag."""
    i = 0
    length = len(definition)
    while i < length:
        char = definition[i]
        if char == "\\" and i + 1 < length:
            following = definition[i + 1]
            if following == "\\":
                i += 1
            elif following == "n":
                char = "\n"
                i += 1
            elif following == "u" and i + 5 < length:
                char = chr(int(definition[i + 2 : i + 6], 16))
                i += 5
            elif following == "U" and i + 9 < length:
                char = chr(int(definition[i + 2 : i + 10], 16))
                i += 9
        if char == "<":
            name = _inline_markup_name(definition, i + 1)
            if name == "BR":
                out.append("\n")
                i += 4
                continue
            if name == "NBSP":
                out.append("\u00a0")
                i += 6
                continue
            if name == "ZWSP":
                out.append("\u200b")
                i += 6
                continue
            if name == "STYLE" and depth < 8:
                consumed = _open_style(definition, i, out, state, depth + 1)
                if consumed is not None:
                    i = consumed + 1
                    continue
            if name == "/STYLE" and depth < 8:
                _close_style(out, state, depth + 1)
                i += 8
                continue
        out.append(char)
        i += 1


def _style_hash_at(text: str, index: int) -> tuple[int, int]:
    """GetStyleHashCode: hash from index (just after ``<style=``) to '>' and the '>' index (0 if none)."""
    value = 0
    for i in range(index, len(text)):
        char = text[i]
        if char == '"':
            continue
        if char == ">":
            return value, i
        value = _int32(((value << 5) + value) ^ _upper_ascii(ord(char)))
    return value, 0


def _open_style(text: str, index: int, out: list[str], state: _StyleState, depth: int) -> int | None:
    style_hash, close_index = _style_hash_at(text, index + 7)
    definition = _STYLES_BY_HASH.get(style_hash)
    if definition is None or close_index == 0:
        return None
    state.stack.append(style_hash)
    _replace_style_definition(definition[0], out, state, depth)
    return close_index


def _close_style(out: list[str], state: _StyleState, depth: int) -> None:
    if not state.stack:
        return
    definition = _STYLES_BY_HASH.get(state.stack.pop())
    if definition is not None:
        _replace_style_definition(definition[1], out, state, depth)


def preprocess_tmp_text(text: str) -> str:
    """PopulateTextProcessingArray for a TextString source with rich text enabled."""
    nul = text.find("\x00")
    if nul >= 0:
        text = text[:nul]
    out: list[str] = []
    state = _StyleState()
    i = 0
    length = len(text)
    while i < length:
        char = text[i]
        if char == "<":
            name = _inline_markup_name(text, i + 1)
            if name == "BR":
                out.append("\n")
                i += 4
                continue
            if name == "NBSP":
                out.append("\u00a0")
                i += 6
                continue
            if name == "ZWSP":
                out.append("\u200b")
                i += 6
                continue
            if name == "STYLE":
                close_index = _open_style(text, i, out, state, 1)
                if close_index is not None:
                    i = close_index + 1
                    continue
            elif name == "/STYLE":
                _close_style(out, state, 1)
                i += 8
                continue
        out.append(char)
        i += 1
    return "".join(out)


@dataclass
class TMPTagAttribute:
    name: str = ""
    value_type: int = VALUE_NONE
    unit: int = UNIT_PIXELS
    value_start: int = 0
    value_length: int = 0


@dataclass
class TMPTag:
    chars: str
    attributes: list[TMPTagAttribute]
    unit: int
    end: int

    @property
    def name(self) -> str:
        return self.attributes[0].name

    def attribute(self, index: int) -> TMPTagAttribute:
        return self.attributes[index] if index < len(self.attributes) else TMPTagAttribute()

    def value(self, index: int = 0) -> str:
        attr = self.attribute(index)
        return self.chars[attr.value_start : attr.value_start + attr.value_length]

    def number(self, index: int = 0) -> float | None:
        attr = self.attribute(index)
        return convert_tmp_float(self.chars, attr.value_start, attr.value_length)


def tokenize_tmp_tag(text: str, start: int) -> TMPTag | None:
    """The lexical half of ValidateHtmlTag. ``start`` is the index just after '<'."""
    chars: list[str] = []
    attributes = [TMPTagAttribute()]
    attribute_index = 0
    attribute_flag = 0
    value_type = VALUE_NONE
    unit = UNIT_PIXELS
    is_tag_set = False

    def next_attribute() -> None:
        nonlocal attribute_index
        attribute_index += 1
        if attribute_index >= TMP_MAX_ATTRIBUTES:
            raise IndexError
        attributes.append(TMPTagAttribute())

    i = start
    try:
        while i < len(text) and text[i] != "\x00" and len(chars) < TMP_TAG_BUFFER_LENGTH and text[i] != "<":
            char = text[i]
            if char == ">":
                return TMPTag("".join(chars), attributes, unit, i)
            chars.append(char)
            count = len(chars)
            attr = attributes[attribute_index]
            if attribute_flag == 1:
                if value_type == VALUE_NONE:
                    if char in "+-." or "0" <= char <= "9":
                        unit = UNIT_PIXELS
                        value_type = attr.value_type = VALUE_NUMERIC
                        attr.value_start = count - 1
                        attr.value_length += 1
                    elif char == "#":
                        unit = UNIT_PIXELS
                        value_type = attr.value_type = VALUE_COLOR
                        attr.value_start = count - 1
                        attr.value_length += 1
                    elif char == '"':
                        unit = UNIT_PIXELS
                        value_type = attr.value_type = VALUE_STRING
                        attr.value_start = count
                    else:
                        unit = UNIT_PIXELS
                        value_type = attr.value_type = VALUE_STRING
                        attr.value_start = count - 1
                        attr.value_length += 1
                elif value_type == VALUE_NUMERIC:
                    if char in "pe% ":
                        attribute_flag = 2
                        value_type = VALUE_NONE
                        unit = UNIT_FONT_UNITS if char == "e" else UNIT_PERCENTAGE if char == "%" else UNIT_PIXELS
                        attr.unit = unit
                        next_attribute()
                    elif attribute_flag != 2:
                        attr.value_length += 1
                elif value_type == VALUE_COLOR:
                    if char != " ":
                        attr.value_length += 1
                    else:
                        attribute_flag = 2
                        value_type = VALUE_NONE
                        unit = UNIT_PIXELS
                        next_attribute()
                elif value_type == VALUE_STRING:
                    if char != '"':
                        attr.value_length += 1
                    else:
                        attribute_flag = 2
                        value_type = VALUE_NONE
                        unit = UNIT_PIXELS
                        next_attribute()
            if char == "=":
                attribute_flag = 1
            if attribute_flag == 0 and char == " ":
                if is_tag_set:
                    return None
                is_tag_set = True
                attribute_flag = 2
                value_type = VALUE_NONE
                unit = UNIT_PIXELS
                next_attribute()
            if attribute_flag == 0:
                attributes[attribute_index].name += char
            if attribute_flag == 2 and char == " ":
                attribute_flag = 0
            i += 1
    except IndexError:
        # TMP indexes past its eight-entry attribute array and throws; treat the tag as invalid.
        return None
    return None


def convert_tmp_float(chars: str, start: int, length: int) -> float | None:
    if start == 0:
        return None
    end = start + length
    is_integer = True
    decimal_multiplier = 0.0
    sign = 1
    index = start
    if index < len(chars) and chars[index] == "+":
        index += 1
    elif index < len(chars) and chars[index] == "-":
        sign = -1
        index += 1
    value = 0.0
    while index < end and index < len(chars):
        char = chars[index]
        if "0" <= char <= "9" or char == ".":
            if char == ".":
                is_integer = False
                decimal_multiplier = 0.1
            elif is_integer:
                value = value * 10 + (ord(char) - 48) * sign
            else:
                value += (ord(char) - 48) * decimal_multiplier * sign
                decimal_multiplier *= 0.1
        elif char == ",":
            return None if value > 32767 else value
        index += 1
    return None if value > 32767 else value


def _convert_tmp_float_until_comma(chars: str, start: int, length: int) -> tuple[float, int]:
    """ConvertToFloat(chars, start, length, out lastIndex): (value, lastIndex); Int16.MinValue when invalid."""
    if start == 0:
        return -32768.0, 0
    end = start + length
    is_integer = True
    decimal_multiplier = 0.0
    sign = 1
    index = start
    if index < len(chars) and chars[index] == "+":
        index += 1
    elif index < len(chars) and chars[index] == "-":
        sign = -1
        index += 1
    value = 0.0
    while index < end and index < len(chars):
        char = chars[index]
        if "0" <= char <= "9" or char == ".":
            if char == ".":
                is_integer = False
                decimal_multiplier = 0.1
            elif is_integer:
                value = value * 10 + (ord(char) - 48) * sign
            else:
                value += (ord(char) - 48) * decimal_multiplier * sign
                decimal_multiplier *= 0.1
        elif char == ",":
            last = index + 1 if index + 1 < end and index + 1 < len(chars) and chars[index + 1] == " " else index
            return (-32768.0 if value > 32767 else value), last
        index += 1
    return (-32768.0 if value > 32767 else value), end


def tmp_attribute_parameters(chars: str, start: int, length: int, limit: int = 16) -> list[float]:
    """GetAttributeParameters: comma separated ConvertToFloat values (m_attributeParameterValues holds 16)."""
    values: list[float] = []
    end_index = start
    while end_index < start + length and len(values) < limit:
        value, end_index = _convert_tmp_float_until_comma(chars, start, length)
        values.append(value)
        length -= (end_index - start) + 1
        start = end_index + 1
    return values


def tmp_hex_to_int(char: str) -> int:
    if "0" <= char <= "9":
        return ord(char) - 48
    if "A" <= char <= "F":
        return ord(char) - 55
    if "a" <= char <= "f":
        return ord(char) - 87
    return 15


def tmp_hex_chars_to_color(chars: str, count: int) -> tuple[int, int, int, int]:
    """HexCharsToColor(char[], tagCount) for ``<#...>`` (4/5/7/9) and ``<color=#...>`` (10/11/13/15)."""

    def pair(high: int, low: int) -> int:
        return tmp_hex_to_int(chars[high]) * 16 + tmp_hex_to_int(chars[low])

    if count == 4:
        return pair(1, 1), pair(2, 2), pair(3, 3), 255
    if count == 5:
        return pair(1, 1), pair(2, 2), pair(3, 3), pair(4, 4)
    if count == 7:
        return pair(1, 2), pair(3, 4), pair(5, 6), 255
    if count == 9:
        return pair(1, 2), pair(3, 4), pair(5, 6), pair(7, 8)
    if count == 10:
        return pair(7, 7), pair(8, 8), pair(9, 9), 255
    if count == 11:
        return pair(7, 7), pair(8, 8), pair(9, 9), pair(10, 10)
    if count == 13:
        return pair(7, 8), pair(9, 10), pair(11, 12), 255
    if count == 15:
        return pair(7, 8), pair(9, 10), pair(11, 12), pair(13, 14)
    return 255, 255, 255, 255


def tmp_hex_range_to_color(chars: str, start: int, length: int) -> tuple[int, int, int, int]:
    """HexCharsToColor(char[], startIndex, length) used by mark / underline / strikethrough colours."""

    def pair(high: int, low: int) -> int:
        return tmp_hex_to_int(chars[start + high]) * 16 + tmp_hex_to_int(chars[start + low])

    if length == 4:
        return pair(1, 1), pair(2, 2), pair(3, 3), 255
    if length == 5:
        return pair(1, 1), pair(2, 2), pair(3, 3), pair(4, 4)
    if length == 7:
        return pair(1, 2), pair(3, 4), pair(5, 6), 255
    if length == 9:
        return pair(1, 2), pair(3, 4), pair(5, 6), pair(7, 8)
    return 255, 255, 255, 255


TMP_NAMED_COLORS: dict[str, tuple[int, int, int, int]] = {
    "red": (255, 0, 0, 255),
    "lightblue": (173, 216, 230, 255),
    "blue": (0, 0, 255, 255),
    "grey": (128, 128, 128, 255),
    "black": (0, 0, 0, 255),
    "green": (0, 255, 0, 255),
    "white": (255, 255, 255, 255),
    "orange": (255, 128, 0, 255),
    "purple": (160, 32, 240, 255),
    "yellow": (255, 235, 4, 255),
}


def _spellings(*names: str) -> frozenset[str]:
    out: set[str] = set()
    for name in names:
        out.add(name)
        out.add(name.upper())
    return frozenset(out)


# Tag names with a live hash case in TMP 3.0.6 ValidateHtmlTag, as spelled (lowercase and ALLCAPS).
TMP_ACCEPTED_TAG_NAMES = _spellings(
    "b",
    "/b",
    "i",
    "/i",
    "s",
    "/s",
    "u",
    "/u",
    "mark",
    "/mark",
    "sub",
    "/sub",
    "sup",
    "/sup",
    "font-weight",
    "/font-weight",
    "pos",
    "/pos",
    "voffset",
    "/voffset",
    "page",
    "nobr",
    "/nobr",
    "size",
    "/size",
    "font",
    "/font",
    "material",
    "/material",
    "space",
    "alpha",
    "link",
    "/link",
    "align",
    "/align",
    "width",
    "/width",
    "color",
    "/color",
    "gradient",
    "/gradient",
    "cspace",
    "/cspace",
    "mspace",
    "/mspace",
    "indent",
    "/indent",
    "line-indent",
    "/line-indent",
    "sprite",
    "lowercase",
    "/lowercase",
    "allcaps",
    "/allcaps",
    "uppercase",
    "/uppercase",
    "smallcaps",
    "/smallcaps",
    "margin",
    "/margin",
    "margin-left",
    "margin-right",
    "line-height",
    "/line-height",
    "noparse",
    "action",
    "/action",
    "scale",
    "/scale",
    "rotate",
    "/rotate",
    "table",
    "/table",
    "tr",
    "/tr",
    "th",
    "/th",
    "td",
    "/td",
) | frozenset({"class", "/a", "/noparse", "/NOPARSE"})
