"""Renderer-neutral display lists for custom-profile card prefabs.

The legacy Pillow renderer and the native emitter must consume the same operation sequence.
In particular, Deck/clip art is intentionally a two-stage operation (cover-resize, then crop),
and the General ``Deck`` widget performs a third Lanczos resize after all overlays are composed.
Collapsing those stages changes pixels even when the final geometry looks identical.

No active card path adds a mask: Leader/full and Deck/clip preserve their historical unmasked
output. ``CardAlphaMaskOp`` only represents the pre-existing opt-in hook on
``compose_deck_card_view`` so replaying that internal API does not silently change behavior.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypeAlias

from src.sekai.profile.custom_profile.general_prefab import rect_transform_box

AssetPath: TypeAlias = str | Path
Blend = Literal["src_over", "src"]
Color = tuple[int, int, int, int]
Rect = tuple[float, float, float, float]
ResourcePolicy = Literal["required", "optional"]
Sampling = Literal["nearest", "bilinear", "bicubic", "lanczos"]


@dataclass(frozen=True, slots=True)
class CardFontRef:
    """Logical card font plus the resolved path a future native emitter can consume."""

    path: AssetPath | None = None
    name: str = "general"
    bold: bool = True


@dataclass(frozen=True, slots=True)
class CardSpriteRef:
    """Unity sprite identity with resolved and compatibility-fallback asset paths."""

    name: str
    path: AssetPath | None = None
    fallback_path: AssetPath | None = None
    resource_policy: ResourcePolicy = "optional"
    # Encoded PNG drawn when ``path`` is missing (a region's embedded localized sprite).
    embedded_png: bytes | None = None


@dataclass(frozen=True, slots=True)
class CardPrefabResources:
    art_path: AssetPath | None
    frame: CardSpriteRef
    attribute: CardSpriteRef
    rarity: CardSpriteRef
    master_rank: CardSpriteRef | None = None
    leader_label: CardSpriteRef | None = None


@dataclass(frozen=True, slots=True)
class CardCoverArtOp:
    """Cover-resize an art asset, then crop the result into the display-list canvas."""

    path: AssetPath
    cover_size: tuple[float, float]
    cover_align: tuple[float, float] = (0.5, 0.5)
    crop_align: tuple[float, float] = (0.5, 0.5)
    sampling: Sampling = "lanczos"
    blend: Blend = "src_over"
    # Source-pixel window (left, top, right, bottom) taken before the resize: the Unity sprite's
    # rect inside its texture. None = the whole file.
    source_rect: Rect | None = None

    def __post_init__(self) -> None:
        if self.blend not in {"src_over", "src"}:
            raise ValueError(f"unsupported card art blend: {self.blend!r}")


@dataclass(frozen=True, slots=True)
class CardRectOp:
    rect: Rect
    fill: Color | None
    blend: Blend = "src"
    round_coordinates: bool = True
    radius: float = 0.0
    outline: Color | None = None
    width: int = 1

    def __post_init__(self) -> None:
        if self.blend not in {"src_over", "src"}:
            raise ValueError(f"unsupported card rect blend: {self.blend!r}")


@dataclass(frozen=True, slots=True)
class CardTextOp:
    text: str
    pos: tuple[float, float]
    size: int
    fill: Color
    anchor: str | None = None
    font: CardFontRef = CardFontRef()


@dataclass(frozen=True, slots=True)
class CardSpriteOp:
    resource: CardSpriteRef
    rect: Rect
    sampling: Sampling = "lanczos"
    # uGUI Image.preserveAspect: the sprite keeps its aspect inside ``rect`` and the spare
    # space goes where the RectTransform pivot (Unity x right, y up) puts it. None = stretch.
    preserve_aspect_pivot: tuple[float, float] | None = None


@dataclass(frozen=True, slots=True)
class CardAlphaMaskOp:
    """Multiply current alpha by a Unity mask, with the historical rounded fallback."""

    resource: CardSpriteRef
    fallback_radius_ratio: float = 0.03
    sampling: Sampling = "lanczos"


CardOp: TypeAlias = CardCoverArtOp | CardRectOp | CardTextOp | CardSpriteOp | CardAlphaMaskOp


@dataclass(frozen=True, slots=True)
class CardDisplayList:
    kind: Literal["full", "deck"]
    size: tuple[int, int]
    ops: tuple[CardOp, ...]
    render_size: tuple[int, int] | None = None
    final_sampling: Sampling = "lanczos"

    def __post_init__(self) -> None:
        if min(self.size) <= 0:
            raise ValueError("a card display list needs positive native dimensions")
        if self.render_size is not None and min(self.render_size) <= 0:
            raise ValueError("a card display list needs positive render dimensions")


def unity_preserve_aspect_rect(rect: Rect, sprite_size: tuple[float, float], pivot: tuple[float, float]) -> Rect:
    """uGUI ``Image.PreserveSpriteAspectRatio`` for an image-space (y-down) ``rect``.

    The sprite shrinks along one axis; Unity moves the rect by ``(old - new) * pivot`` in its
    y-up space, so pivot (0, 0) keeps the bottom-left corner.
    """

    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    sprite_w, sprite_h = sprite_size
    if width <= 0.0 or height <= 0.0 or sprite_w <= 0.0 or sprite_h <= 0.0:
        return rect
    sprite_ratio = sprite_w / sprite_h
    if sprite_ratio > width / height:
        new_height = width / sprite_ratio
        new_bottom = bottom - (height - new_height) * pivot[1]
        return (left, new_bottom - new_height, right, new_bottom)
    new_width = height * sprite_ratio
    new_left = left + (width - new_width) * pivot[0]
    return (new_left, top, new_left + new_width, bottom)


DECK_CARD_LV_COLOR: Color = (68, 68, 102, 255)
DECK_CARD_PLATE_COLOR: Color = (255, 255, 255, 255)
MEMBER_CUTOUT_TEXTURE_SIZE = (600, 576)
MEMBER_CUTOUT_DECK_SPRITE_RECT = (136.0, 64.0, 312.0, 512.0)


def build_card_rarity_ops(
    resource: CardSpriteRef,
    positions: tuple[Rect, ...] | list[Rect],
    count: int,
) -> tuple[CardSpriteOp, ...]:
    # Every Rarity/Img in the card prefabs is a preserveAspect Image with pivot (0, 0).
    return tuple(
        CardSpriteOp(resource, rect, preserve_aspect_pivot=(0.0, 0.0))
        for rect in positions[: max(0, min(4, int(count)))]
    )


def build_deck_card_level_ops(
    size: tuple[int, int],
    level: int,
    *,
    font: CardFontRef = CardFontRef(),
) -> tuple[CardOp, ...]:
    lv_rect = rect_transform_box(
        size,
        (0.0, 0.0),
        (1.0, 0.0),
        (0.0, 0.0),
        (0.0, 56.38999938964844),
        (0.5, 0.0),
    )
    text_rect = rect_transform_box(
        (lv_rect[2] - lv_rect[0], lv_rect[3] - lv_rect[1]),
        (0.0, 0.0),
        (0.0, 1.0),
        (12.9, 0.7),
        (117.76000213623047, -9.569999694824219),
        (0.0, 0.5),
    )
    text_rect = (
        text_rect[0] + lv_rect[0],
        text_rect[1] + lv_rect[1],
        text_rect[2] + lv_rect[0],
        text_rect[3] + lv_rect[1],
    )
    return (
        # DeckCardView ``Lv``: an Image with no sprite (a solid quad) coloured (0.2667, 0.2667, 0.4, 1).
        CardRectOp(lv_rect, DECK_CARD_LV_COLOR, blend="src"),
        CardTextOp(
            deck_card_level_text(level),
            (text_rect[0], (text_rect[1] + text_rect[3]) / 2.0),
            28,
            (255, 255, 255, 255),
            "lm",
            font,
        ),
    )


def deck_card_level_text(level: int) -> str:
    """``DeckCardView`` level label: one- digit levels get two spaces after ``Lv.``."""

    value = max(1, int(level))
    return f"Lv.{'  ' if value <= 9 else ''}{value}"


def image_header_size(path: AssetPath | None) -> tuple[int, int] | None:
    """Pixel size from a PNG or WebP header without decoding (None if unreadable/other)."""

    if path is None:
        return None
    try:
        with Path(path).open("rb") as handle:
            header = handle.read(32)
    except OSError:
        return None
    if header[:8] == b"\x89PNG\r\n\x1a\n" and header[12:16] == b"IHDR":
        width, height = int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")
    elif header[:4] == b"RIFF" and header[8:12] == b"WEBP" and len(header) >= 30:
        chunk = header[12:16]
        if chunk == b"VP8X":
            width = 1 + int.from_bytes(header[24:27], "little")
            height = 1 + int.from_bytes(header[27:30], "little")
        elif chunk == b"VP8 ":
            width = int.from_bytes(header[26:28], "little") & 0x3FFF
            height = int.from_bytes(header[28:30], "little") & 0x3FFF
        elif chunk == b"VP8L":
            bits = int.from_bytes(header[21:25], "little")
            width = 1 + (bits & 0x3FFF)
            height = 1 + ((bits >> 14) & 0x3FFF)
        else:
            return None
    else:
        return None
    return (width, height) if width > 0 and height > 0 else None


def member_cutout_deck_source_rect(source_size: tuple[int, int] | None) -> Rect | None:
    """Crop window of Sprite ``deck`` when ``source_size`` is the whole member_cutout texture.

    ``character/member_cutout/<asset>`` holds one 600x576 texture (``normal`` or
    ``after_training``) with several sprites; DeckCardView loads Sprite ``deck``, rect
    (136, 64, 312, 512) in Unity texture space (origin bottom left), the same in every bundle.
    The asset mirror stores the whole texture, so take that window from the file. Any other size
    is treated as the sprite itself.
    """

    if source_size != MEMBER_CUTOUT_TEXTURE_SIZE:
        return None
    x, y, w, h = MEMBER_CUTOUT_DECK_SPRITE_RECT
    top = MEMBER_CUTOUT_TEXTURE_SIZE[1] - y - h
    return (x, top, x + w, top + h)


def build_deck_leader_label_op(
    size: tuple[int, int],
    resource: CardSpriteRef,
) -> CardSpriteOp:
    return CardSpriteOp(
        resource,
        rect_transform_box(
            size,
            (1.0, 1.0),
            (1.0, 1.0),
            (0.0, 0.0),
            (164.0, 94.0),
            (1.0, 1.0),
        ),
    )


def build_deck_card_overlay_ops(
    size: tuple[int, int],
    resources: CardPrefabResources,
    rarity_count: int,
    *,
    attr_x: float,
    leader: bool,
) -> tuple[CardSpriteOp, ...]:
    ops: list[CardSpriteOp] = [
        CardSpriteOp(resources.frame, (0.0, 0.0, float(size[0]), float(size[1]))),
        CardSpriteOp(
            resources.attribute,
            rect_transform_box(
                size,
                (0.0, 1.0),
                (0.0, 1.0),
                (attr_x, 0.0),
                (64.0, 68.0),
                (0.0, 1.0),
            ),
        ),
    ]
    # Rarity (DeckCardView in general/deck, and member/clipsizecardcontentview): pivot/anchor
    # bottom-left at (5, 64), scale 0.8, HorizontalLayoutGroup spacing 0 over Img children whose
    # LayoutElement prefers 55 x 55 -> 44 px cells at x = 5, 49, 93, 137.
    star_size = 55.0 * 0.8
    star_positions = tuple(
        (
            5.0 + index * star_size,
            size[1] - 64.0 - star_size,
            5.0 + (index + 1) * star_size,
            size[1] - 64.0,
        )
        for index in range(4)
    )
    ops.extend(build_card_rarity_ops(resources.rarity, star_positions, rarity_count))
    if resources.master_rank is not None:
        ops.append(
            CardSpriteOp(
                resources.master_rank,
                rect_transform_box(
                    size,
                    (1.0, 0.0),
                    (1.0, 0.0),
                    (1.4, 0.8),
                    (88.0 * 0.95, 88.0 * 0.95),
                    (1.0, 0.0),
                ),
            )
        )
    if leader and resources.leader_label is not None:
        ops.append(build_deck_leader_label_op(size, resources.leader_label))
    return tuple(ops)


def build_full_card_overlay_ops(
    size: tuple[int, int],
    resources: CardPrefabResources,
    rarity_count: int,
) -> tuple[CardSpriteOp, ...]:
    ops: list[CardSpriteOp] = [
        CardSpriteOp(resources.frame, (0.0, 0.0, float(size[0]), float(size[1]))),
        CardSpriteOp(
            resources.attribute,
            rect_transform_box(
                size,
                (1.0, 1.0),
                (1.0, 1.0),
                (-40.0, 0.0),
                (88.0, 92.0),
                (1.0, 1.0),
            ),
        ),
    ]
    star_positions = (
        (
            24.2 + 0.37,
            size[1] - (17.0 + 10.75998592376709 + 55.7599983215332),
            24.2 + 0.37 + 55.7599983215332,
            size[1] - (17.0 + 10.75998592376709),
        ),
        (
            24.2 + 0.37,
            size[1] - (17.0 + 58.81999969482422 + 55.7599983215332),
            24.2 + 0.37 + 55.7599983215332,
            size[1] - (17.0 + 58.81999969482422),
        ),
        (
            24.2 + 0.37,
            size[1] - (17.0 + 106.88999938964844 + 55.7599983215332),
            24.2 + 0.37 + 55.7599983215332,
            size[1] - (17.0 + 106.88999938964844),
        ),
        (
            24.2 + 0.37,
            size[1] - (17.0 + 154.9600067138672 + 55.7599983215332),
            24.2 + 0.37 + 55.7599983215332,
            size[1] - (17.0 + 154.9600067138672),
        ),
    )
    ops.extend(build_card_rarity_ops(resources.rarity, star_positions, rarity_count))
    if resources.master_rank is not None:
        ops.append(
            CardSpriteOp(
                resources.master_rank,
                rect_transform_box(
                    size,
                    (1.0, 0.0),
                    (1.0, 0.0),
                    (-24.0, 24.0),
                    (104.0, 104.0),
                    (1.0, 0.0),
                ),
            )
        )
    return tuple(ops)


def build_full_card_display_list(
    *,
    size: tuple[int, int],
    resources: CardPrefabResources,
    rarity_count: int,
    show_detail: bool,
) -> CardDisplayList:
    if resources.art_path is None:
        raise ValueError("a full card display list needs a card art path")
    ops: list[CardOp] = [
        CardCoverArtOp(
            resources.art_path,
            (float(size[0]), float(size[1])),
            blend="src",
        )
    ]
    if show_detail:
        ops.extend(build_full_card_overlay_ops(size, resources, rarity_count))
    return CardDisplayList("full", size, tuple(ops))


def build_deck_card_display_list(
    *,
    native_size: tuple[int, int],
    art_size: tuple[float, float],
    crop_align_y: float,
    resources: CardPrefabResources,
    rarity_count: int,
    level: int,
    leader: bool,
    show_detail: bool,
    attr_x: float,
    mask: CardSpriteRef | None = None,
    render_size: tuple[int, int] | None = None,
    font: CardFontRef = CardFontRef(),
    source_rect: Rect | None = None,
) -> CardDisplayList:
    if resources.art_path is None:
        raise ValueError("a deck card display list needs a card art path")
    ops: list[CardOp] = [
        # FrameMask: a sprite-less white Image with showMaskGraphic, so transparent art shows white.
        CardRectOp((0.0, 0.0, float(native_size[0]), float(native_size[1])), DECK_CARD_PLATE_COLOR, blend="src"),
        CardCoverArtOp(
            resources.art_path,
            art_size,
            crop_align=(0.5, crop_align_y),
            blend="src_over",
            source_rect=source_rect,
        ),
    ]
    if show_detail:
        ops.extend(build_deck_card_level_ops(native_size, level, font=font))
    if mask is not None:
        ops.append(CardAlphaMaskOp(mask))
    if show_detail:
        ops.extend(
            build_deck_card_overlay_ops(
                native_size,
                resources,
                rarity_count,
                attr_x=attr_x,
                leader=leader,
            )
        )
    return CardDisplayList("deck", native_size, tuple(ops), render_size)


def build_empty_deck_card_display_list(size: tuple[int, int]) -> CardDisplayList:
    """Build the historical rounded placeholder used for a missing General Deck member."""

    rect = (0.0, 0.0, float(size[0] - 1), float(size[1] - 1))
    return CardDisplayList(
        "deck",
        size,
        (
            CardRectOp(rect, (226, 232, 240, 255), radius=8),
            CardRectOp(
                rect,
                None,
                radius=8,
                outline=(170, 183, 198, 255),
                width=2,
            ),
        ),
    )


def __getattr__(name):
    # Keep legacy imports working without loading Pillow for display-list consumers.
    if name in (
        "PillowAssetLoader",
        "PillowCardAdapter",
        "PillowFontFactory",
        "PillowSpriteLoader",
        "PillowSpritePaster",
    ):
        from importlib import import_module

        return getattr(import_module(".pillow_card_prefab", __package__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
