"""The game's TMP default sprite asset (EmojiOne) and TMP's sprite rules.

TMP Settings in the client (Resources "TMP Settings") names ``Sprite Assets/EmojiOne`` as the default
sprite asset, with emoji support on, no global fallback fonts and no default font asset. None of the
custom-profile fonts maps any of the 16 code points below, so in game these characters always render
as EmojiOne sprites (TMP_Text.GetTextElement falls through to the default sprite asset), and
``<sprite=N>`` / ``<sprite name="..">`` / ``<sprite index=N>`` draw from the same sheet.

The tables are the client's own (Resources ``Sprite Assets/EmojiOne``, the copy TMP Settings
references); the 512x512 sheet (the client's EmojiOne texture) ships with this package as
``resources/tmp_emojione.rgba.zlib``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct
import threading
import zlib

# The client texture (ETC2, as the GPU decodes it) stored as zlib-deflated raw RGBA8, top row first.
TMP_SPRITE_SHEET_PATH = Path(__file__).resolve().parent / "resources" / "tmp_emojione.rgba.zlib"
TMP_SPRITE_SHEET_SIZE = (512, 512)
# Resources.Load("Sprite Assets/" + name) is case-insensitive; only this asset exists there.
TMP_SPRITE_ASSET_RESOURCE_NAME = "emojione"


@dataclass(frozen=True)
class TMPSpriteGlyph:
    """TMP_SpriteGlyph: metrics in sheet pixels, rect with a bottom-left origin."""

    width: float
    height: float
    bearing_x: float
    bearing_y: float
    advance: float
    rect: tuple[int, int, int, int]
    scale: float = 1.0


@dataclass(frozen=True)
class TMPSpriteCharacter:
    unicode: int
    glyph: int
    name: str
    scale: float = 1.0


def tmp_simple_hash(value: str) -> int:
    """TMP_TextUtilities.GetSimpleHashCode / a tag attribute's valueHashCode (case-sensitive)."""

    code = 0
    for char in value:
        code = ((code << 5) + code) ^ ord(char)
        code = (code + 0x80000000) % 0x100000000 - 0x80000000
    return code


_BEARING_Y = 115.5999984741211
TMP_SPRITE_GLYPHS: tuple[TMPSpriteGlyph, ...] = tuple(
    TMPSpriteGlyph(128.0, 128.0, 0.0, _BEARING_Y, 128.0, (128 * (index % 4), 384 - 128 * (index // 4), 128, 128))
    for index in range(16)
)

TMP_SPRITE_CHARACTERS: tuple[TMPSpriteCharacter, ...] = (
    TMPSpriteCharacter(0x1F60A, 0, "Smiling face with smiling eyes"),
    TMPSpriteCharacter(0x1F60B, 1, "1f60b"),
    TMPSpriteCharacter(0x1F60D, 2, "1f60d"),
    TMPSpriteCharacter(0x1F60E, 3, "1f60e"),
    TMPSpriteCharacter(0x1F600, 4, "Grinning face"),
    TMPSpriteCharacter(0x1F601, 5, "1f601"),
    TMPSpriteCharacter(0x1F602, 6, "Face with tears of joy"),
    TMPSpriteCharacter(0x1F603, 7, "1f603"),
    TMPSpriteCharacter(0x1F604, 8, "1f604"),
    TMPSpriteCharacter(0x1F605, 9, "1f605"),
    TMPSpriteCharacter(0x1F606, 10, "1f606"),
    TMPSpriteCharacter(0x1F609, 11, "1f609"),
    TMPSpriteCharacter(0x1F618, 12, "1f618"),
    TMPSpriteCharacter(0x1F923, 13, "1f923"),
    TMPSpriteCharacter(0x263A, 14, "263a"),
    TMPSpriteCharacter(0x2639, 15, "2639"),
)

# unicode -> sprite character index (TMP_SpriteAsset.spriteCharacterLookupTable).
TMP_SPRITE_BY_UNICODE: dict[int, int] = {sprite.unicode: index for index, sprite in enumerate(TMP_SPRITE_CHARACTERS)}
# name hash -> sprite character index (SearchForSpriteByHashCode, first match wins).
TMP_SPRITE_BY_NAME_HASH: dict[int, int] = {}
for _index, _sprite in enumerate(TMP_SPRITE_CHARACTERS):
    TMP_SPRITE_BY_NAME_HASH.setdefault(tmp_simple_hash(_sprite.name), _index)


@dataclass(frozen=True)
class TMPSpriteRef:
    """One sprite element: the sprite character index and the m_spriteColor / m_tintSprite in effect.

    ``color`` is straight RGBA 0..255. Unicode sprites always carry white (GenerateTextMesh resets
    m_spriteColor for them) but keep the m_tintSprite of the last <sprite> tag.
    """

    index: int
    color: tuple[int, int, int, int] = (255, 255, 255, 255)
    tint: bool = False

    @property
    def glyph(self) -> TMPSpriteGlyph:
        return TMP_SPRITE_GLYPHS[TMP_SPRITE_CHARACTERS[self.index].glyph]

    @property
    def character(self) -> TMPSpriteCharacter:
        return TMP_SPRITE_CHARACTERS[self.index]


def _f32(value: float) -> float:
    return struct.unpack("f", struct.pack("f", value))[0]


def tmp_color32_multiply(x: int, y: int) -> int:
    """TMPro Color32.Multiply for one channel: (byte)((x / 255f) * (y / 255f) * 255) in float32."""

    return int(_f32(_f32(_f32(x / 255.0) * _f32(y / 255.0)) * 255.0))


def tmp_sprite_vertex_color(
    sprite: TMPSpriteRef, vertex_color: tuple[int, int, int, int], font_alpha: int
) -> tuple[int, int, int, int]:
    """TMP_Text.SaveSpriteVertexInfo (m_tintAllSprites off, no gradients).

    ``vertex_color`` is m_htmlColor at the sprite, ``font_alpha`` m_fontColor32.a. The alpha rule
    is TMP's own: a sprite alpha below the text's base alpha is limited by the vertex alpha, any
    other sprite alpha becomes the base alpha (so <alpha> alone never fades a sprite).
    """

    r, g, b, a = sprite.color
    if sprite.tint:
        r, g, b, a = (tmp_color32_multiply(x, y) for x, y in zip(sprite.color, vertex_color))
    if a < font_alpha:
        a = a if a < vertex_color[3] else vertex_color[3]
    else:
        a = font_alpha
    return r, g, b, a


def tmp_sprite_uv_rect(glyph: TMPSpriteGlyph) -> tuple[int, int, int, int]:
    """The glyph rect in top-left image pixels: (left, top, right, bottom)."""

    x, y, width, height = glyph.rect
    sheet_height = TMP_SPRITE_SHEET_SIZE[1]
    return x, sheet_height - (y + height), x + width, sheet_height - y


_SHEET_LOCK = threading.Lock()
_SHEET_RGBA: bytes | None = None


def tmp_sprite_sheet_rgba() -> bytes:
    """The sheet as straight RGBA8 bytes, top row first (inflated once per process, no Pillow)."""

    global _SHEET_RGBA
    with _SHEET_LOCK:
        if _SHEET_RGBA is None:
            raw = zlib.decompress(TMP_SPRITE_SHEET_PATH.read_bytes())
            width, height = TMP_SPRITE_SHEET_SIZE
            if len(raw) != width * height * 4:
                raise ValueError(f"unexpected TMP sprite sheet size {len(raw)} bytes")
            _SHEET_RGBA = raw
        return _SHEET_RGBA
