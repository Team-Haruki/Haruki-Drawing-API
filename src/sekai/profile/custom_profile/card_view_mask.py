"""The rounded mask of the whole custom-profile card (JP 7.1.0 ``ProfileCardView``).

``ScreenLayerCustomProfileViewer/.../ProfileCardView`` (1830 x 813) carries an enabled uGUI
``Mask`` (showMaskGraphic = 1) whose graphic is a white sliced ``bg_base_r20_wh`` (50 x 50,
border 24 on every side, 1 sprite pixel = 1 canvas unit). So:

* the graphic itself is drawn: white with the sliced sprite's alpha (rounded, anti-aliased), and
* every card element is clipped by the stencil that graphic writes. uGUI's stencil material
  alpha-clips at 0.001, so the clip is hard: a pixel is kept where the sampled alpha > 0.001.

The output canvas is the card view scaled by ``scale`` (2048 / 1830, 909 / 813), so each corner
quad is ``24 * scale`` pixels and samples sprite pixels 0..24 bilinearly at pixel centres, like
the GPU. The straight edges and the centre of the sprite are opaque, so only the corners differ
from a full rectangle.

The native path builds both masks with the standard library only (production has no Pillow).
"""

from __future__ import annotations

import base64
from functools import cache
import io
import math
import struct
import zlib

CARD_VIEW_MASK_SPRITE = "bg_base_r20_wh"
CARD_VIEW_MASK_BORDER = 24
# uGUI's stencil material clips at alpha 0.001 (UNITY_UI_ALPHACLIP).
CARD_VIEW_STENCIL_ALPHA = 0.001
# Alpha of bg_base_r20_wh (JP 7.1.0 CommonAtlas, 50 x 50, rows top to bottom), zlib + base64.
# Raw bytes rather than the PNG, so the native path never needs a PNG decoder.
_R20_SIZE = (50, 50)
_R20_ALPHA_ZLIB_B64 = (
    "eNrt1k1qwlAUhuEj7SBIB1IUOilkFf5spGQjpaELSJwHYsQNOIgKxZUYHEtGoSZpJ8VYkZ5eBUPUJN7PWaHv+D6gJLnnEGVr"
    "6u4sXnPaJp65ry0qSjUXnJtvqHnn61bChSVWnSqVY6CFXFqonQibL2Znxd2UJZpWU3AjBQRJxYAlsw9/mqXT9qAWyYvgYSf6"
    "DNQT4BEBnIinb0KCDaIAEz61Gaylo0IfosL1UDGPUBF9owIG//39NihYh6hYwm+7N0bF6Bn+apvwzUA+BhZEBiZMMS9X6C1K"
    "PURY+2nwKQ/CxnUTB/hdzmEOKhM5MFHS0Vl9kxq1SnYDcC6Dwe3JlrEsP//+dLbJNMo2mS/nPndb6gY/opyZbKqFK1bnZex9"
    "bDMXeewN9fbxmV83IGLq"
)


@cache
def _sprite_alpha() -> tuple[int, int, bytes]:
    alpha = zlib.decompress(base64.b64decode(_R20_ALPHA_ZLIB_B64))
    width, height = _R20_SIZE
    if len(alpha) != width * height:  # pragma: no cover - constant data
        raise ValueError("corrupt embedded card-view mask sprite")
    return width, height, alpha


def _sample(width: int, height: int, alpha: bytes, u: float, v: float) -> float:
    """Bilinear alpha (0..1) at sprite pixel coordinates ``u, v`` (texel centres at i + 0.5)."""

    x = min(max(u - 0.5, 0.0), width - 1.0)
    y = min(max(v - 0.5, 0.0), height - 1.0)
    x0, y0 = math.floor(x), math.floor(y)
    x1, y1 = min(x0 + 1, width - 1), min(y0 + 1, height - 1)
    fx, fy = x - x0, y - y0
    top = alpha[y0 * width + x0] * (1.0 - fx) + alpha[y0 * width + x1] * fx
    bottom = alpha[y1 * width + x0] * (1.0 - fx) + alpha[y1 * width + x1] * fx
    return (top * (1.0 - fy) + bottom * fy) / 255.0


def card_view_corner_alpha(size: tuple[int, int], scale: tuple[float, float]) -> dict[tuple[int, int], float]:
    """Sampled mask alpha for every output pixel inside a corner quad (all others are 1)."""

    width, height, alpha = _sprite_alpha()
    border = CARD_VIEW_MASK_BORDER
    corner_w = border * scale[0]
    corner_h = border * scale[1]
    out_w, out_h = size
    values: dict[tuple[int, int], float] = {}
    # A pixel belongs to a corner quad when its centre lies inside it; the rest of the sliced
    # sprite (edges and centre) is opaque.
    for py in range(min(math.ceil(corner_h - 0.5), out_h // 2)):
        v_top = (py + 0.5) / corner_h * border
        for px in range(min(math.ceil(corner_w - 0.5), out_w // 2)):
            u_left = (px + 0.5) / corner_w * border
            # Each output corner samples its own sprite corner (mirrored offsets from the far edge).
            for ox, oy, u, v in (
                (px, py, u_left, v_top),
                (out_w - 1 - px, py, width - u_left, v_top),
                (px, out_h - 1 - py, u_left, height - v_top),
                (out_w - 1 - px, out_h - 1 - py, width - u_left, height - v_top),
            ):
                values[(ox, oy)] = _sample(width, height, alpha, u, v)
    return values


def _encode_white_png(width: int, height: int, alpha_at: dict[tuple[int, int], int]) -> bytes:
    """A white RGBA PNG whose alpha is 255 except at ``alpha_at`` (standard library only)."""

    opaque_row = b"\x00" + b"\xff" * (width * 4)
    rows = [opaque_row] * height
    edited: dict[int, bytearray] = {}
    for (x, y), value in alpha_at.items():
        row = edited.setdefault(y, bytearray(opaque_row))
        row[1 + x * 4 + 3] = value
    for y, row in edited.items():
        rows[y] = bytes(row)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    body = zlib.compress(b"".join(rows), 6)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", body) + chunk(b"IEND", b"")


@cache
def card_view_mask_pngs(size: tuple[int, int], scale: tuple[float, float]) -> tuple[bytes, bytes]:
    """``(graphic, stencil)`` PNGs at the output size, built without Pillow.

    ``graphic`` is the white mask graphic (sprite alpha); ``stencil`` is the hard clip (alpha
    255 where the sampled alpha > 0.001, else 0). Both are white RGBA.
    """

    corners = card_view_corner_alpha(size, scale)
    graphic = {xy: round(value * 255) for xy, value in corners.items()}
    stencil = {xy: (255 if value > CARD_VIEW_STENCIL_ALPHA else 0) for xy, value in corners.items()}
    return _encode_white_png(*size, graphic), _encode_white_png(*size, stencil)


def apply_card_view_mask(image, scale: tuple[float, float]):
    """Pillow: clip a finished card (drawn over the mask graphic) to the stencil, in place."""

    from src.sekai.profile.custom_profile.pillow_runtime import Image, ImageChops

    _graphic, stencil = card_view_mask_pngs(image.size, scale)
    stencil_alpha = Image.open(io.BytesIO(stencil)).getchannel("A")
    image.putalpha(ImageChops.multiply(image.getchannel("A"), stencil_alpha))
    # Clipped pixels are fully transparent black, as the native (premultiplied) output has them.
    image.paste((0, 0, 0, 0), (0, 0), ImageChops.invert(stencil_alpha))
    return image


def card_view_graphic(size: tuple[int, int], scale: tuple[float, float]):
    """Pillow: the white mask graphic every card is drawn on."""

    from src.sekai.profile.custom_profile.pillow_runtime import Image

    graphic, _stencil = card_view_mask_pngs(size, scale)
    return Image.open(io.BytesIO(graphic)).convert("RGBA")
