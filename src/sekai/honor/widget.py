"""The honor badge as ONE plot.py widget tree, drawn by whichever backend renders it.

``HonorBadgeBox`` is a transcription of the old pure-Pillow ``_compose_full_honor_image_sync``
into ``Painter`` primitives. The badge is an absolute-coordinate composite (fixed canvas size
per honor type, background, frame overlay, chara icons at computed offsets, measured text, rank
stars, alpha mask), not a flow layout, so it takes the same shape as
``profile.drawer.CardFullThumbnailBox``: a custom ``Widget`` whose ``_draw_content`` emits raw
absolute-coordinate ops. Pillow executes them; ``IRPainter`` translates the same ops into Render
IR. One layout, both backends — the badge geometry no longer exists twice.

Op-for-op notes (the Pillow output is the ground truth this reproduces pixel for pixel):

- the base art (``honor_img`` / the bonds background) IS the canvas in the legacy composer, so it
  goes through ``paste_src`` (Porter-Duff Src, a verbatim four-channel write). ``paste`` would
  square the alpha of its anti-aliased corners over the empty canvas, and ``paste_with_alpha_blend``
  would zero the rgb UNDER those transparent corners — which Pillow's paste-lerp reads back when
  the frame's AA edge crosses them (up to 228/255 on ~200 px). See ``Painter.paste_src``.
- every OVERLAY (frame, level icons, rank, scroll, word, medal, stars, the bonds left half, the
  empty slot art) keeps the legacy ``img.paste(x, pos, x)`` alpha-lerp via the explicit
  ``paste_resized_clipped(..., blend="paste_lerp")`` primitive.
- the two bonds chara icons use the shared ``BondsHonorPlan`` and
  ``Painter.paste_resized_clipped``: resize the FULL source 0.8x, then clip it at the destination
  mid-line. Passing ``src_rect`` would crop in SOURCE pixels BEFORE the fit — the opposite order,
  and the reason the old hand-built IR drifted from Pillow by up to 52/255 on 2387 px. The Pillow
  adapter performs that operation directly; IR lowers it to a rectangular Group clip around a
  full-source Image, so the native path does not create cropped ``mem:`` rasters.
- ``push_mask``/``pop_mask`` (alpha multiply = Skia's DstIn) replaces
  ``img.putalpha(mask.split()[3])``. Because the masked layer is opaque (solid background + the
  src-over icons), multiply and putalpha's replace agree pixel for pixel — one mask semantic on
  both backends.

The ONE intentional deviation from the legacy Pillow output, in the bonds branch when the request
carries NO mask (unreachable for real bonds honors — the mask is what gives the badge its shape):
the legacy lerp-pasted the icons and had no ``putalpha`` to undo the alpha it dragged down, so the
badge kept translucent speckles (alpha 191-252) along the icons' AA outlines, over an opaque
background. Src-over leaves them opaque, which is what the Skia backend has always rendered. RGB is
unchanged; every other branch — including the empty slot, all three rank overlays, and bonds with a
mask — is byte-identical to the composer this replaced.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.sekai.base.painter import Painter
from src.sekai.base.paint_types import ImageTint
from src.sekai.base.plot import Canvas, Widget
from src.sekai.base.utils import ImageSource

from .bonds_plan import (
    BondsMaskPlan,
    FullResizeClipOp,
    build_bonds_honor_plan,
    build_game_bonds_honor_plan,
)
from .model import HonorRequest
from .ui_sprites import honor_ui_sprite

# Geometry below is UIPartsHonorImage / UIPartsRankLiveHonorImage / UIPartsLiveMasterHonorLevel
# of the JP 7.1.0 client (prefab rects converted to top-left badge pixels; main 380x80, sub 180x80).

# UIPartsHonorMedal: RawImage stretched to the slot's medal rect.
MEDAL_RECT_MAIN = (0, 0, 64, 72)
MEDAL_RECT_SUB = (0, 0, 52, 58)

# UIPartsHonorLevel: 16x16 icons, container anchored bottom-left; the first icon's top-left.
LEVEL_ICON_ORIGIN = (51, 64)
LEVEL_ICON_STEP = 16

# Birthday "uniqueLevels": 16x16 RawImages, lower-centre layout, one per level.
UNIQUE_LEVEL_ICON = 16

# UIPartsRankLiveHonorImage: the tier image is stretched into these rects.
RANK_MATCH_RECT_MAIN = (200, 1, 180, 78)
RANK_MATCH_RECT_SUB = (11, 40, 158, 40)

# UIPartsLiveMasterHonorLevel.
LIVE_MASTER_SCROLL_RECT_MAIN = (218, 2, 101, 75)  # (218.2, 2.5) 101x75
LIVE_MASTER_SCROLL_RECT_SUB = (40, 2, 101, 75)  # (40, 2.5) 101x75
LIVE_MASTER_STAR = 18
LIVE_MASTER_STAR_CENTRE = (190.0, 40.0)
# Star centres relative to LIVE_MASTER_STAR_CENTRE, y down; main slot only.
LIVE_MASTER_STAR_OFFSETS = (
    (41.93, 29.17),
    (34.09, 17.24),
    (26.67, 3.22),
    (34.09, -11.3),
    (41.93, -25.2),
    (113.9, 29.17),
    (121.8, 16.75),
    (129.1, 3.22),
    (121.8, -11.3),
    (113.9, -25.2),
)
# RankLive.NumberView: digits 16x22 (number_1 13x22), spacing -0.42, upper-centre aligned,
# container scale 0.891 centred at (268.7, 60.01) main / (90.5, 60.01) sub, 17.95 high.
LIVE_MASTER_DIGIT_SCALE = 0.891
LIVE_MASTER_DIGIT_SPACING = -0.42
LIVE_MASTER_DIGIT_CENTRE_X_MAIN = 268.7
LIVE_MASTER_DIGIT_CENTRE_X_SUB = 90.5
LIVE_MASTER_DIGIT_TOP = 60.01 - 17.95 * 0.891 / 2


# gameCharacterUnits.colorCode of the 26 base units (JP 7.1.0); every virtual-singer unit variant
# shares its character's colour. Used when a bonds request names no colours: the background path
# ``.../bonds/<gameCharacterId>[_sub].png`` identifies the character.
BONDS_CHARACTER_UNIT_COLORS = {
    1: "#33aaee",
    2: "#ffdd44",
    3: "#ee6666",
    4: "#bbdd22",
    5: "#ffccaa",
    6: "#99ccff",
    7: "#ffaacc",
    8: "#99eedd",
    9: "#ff6699",
    10: "#00bbdd",
    11: "#ff7722",
    12: "#0077dd",
    13: "#ffbb00",
    14: "#ff66bb",
    15: "#33dd99",
    16: "#bb88ee",
    17: "#bb6688",
    18: "#8888cc",
    19: "#ccaa88",
    20: "#ddaacc",
    21: "#33ccbb",
    22: "#ffcc11",
    23: "#ffee11",
    24: "#ffbbcc",
    25: "#dd4444",
    26: "#3366cc",
}


def _hex_color(value: str | None) -> tuple[int, int, int, int] | None:
    text = str(value or "").strip().lstrip("#")
    if len(text) not in (6, 8):
        return None
    try:
        channels = [int(text[i : i + 2], 16) for i in range(0, len(text), 2)]
    except ValueError:
        return None
    return (*channels[:3], channels[3] if len(channels) == 4 else 255)


def bonds_unit_color(explicit: str | None, background_path: object) -> tuple[int, int, int, int] | None:
    """The unit colour for one bonds side: the request's colour, else the character's base colour."""

    if color := _hex_color(explicit):
        return color
    stem = str(background_path or "").replace("\\", "/").rsplit("/", 1)[-1].split(".", 1)[0]
    stem = stem.removesuffix("_sub")
    if stem.isdigit():
        return _hex_color(BONDS_CHARACTER_UNIT_COLORS.get(int(stem)))
    return None


def honor_group_uses_scroll_level(group_type: str | None) -> bool:
    """Live-master honors (request group ``fc_ap``): the only honors with the scroll and stars."""

    return group_type == "fc_ap"


def honor_level_icon_count(level: int) -> int:
    """UIPartsHonorLevel.SetValue: ``(level - 1) % 10 + 1`` icons (C# remainder)."""

    if level <= 0:
        return 0
    return (level - 1) % 10 + 1


def honor_level_icon_slots(level: int) -> list[tuple[int, bool]]:
    """(slot, upgraded) per visible icon slot: icon i sits in slot i % 5 and icons 5..9 replace
    the plain icon of their slot with ``icon_degreeLv6``."""

    count = honor_level_icon_count(level)
    return [(slot, slot + 5 < count) for slot in range(min(count, 5))]


def event_rank_position(rank: tuple[int, int], is_main: bool) -> tuple[int, int]:
    """HonorUtility.UpdateRankView: native size, centred on the slot; a 150 wide main image moves
    right by 75 and a 120 wide sub image down by 21."""

    w, h = rank
    if is_main:
        return (round(190 - w / 2 + (75 if w == 150 else 0)), round(40 - h / 2))
    return (round(90 - w / 2), round(40 - h / 2 + (21 if w == 120 else 0)))


def live_master_lit_star_count(level: int) -> int:
    """UpdateStarImages: ``level % 10`` lit stars, all ten when the remainder is 0."""

    remainder = level % 10
    return 10 if remainder == 0 else remainder


def _size_of(source: ImageSource) -> tuple[int, int]:
    return (int(source.size[0]), int(source.size[1]))


def honor_badge_size(rqd: HonorRequest, images: dict[str, ImageSource | None]) -> tuple[int, int] | None:
    """Canvas size of the badge, or ``None`` when the request is not renderable (the legacy
    composer returned ``None`` for exactly these cases and the caller falls back / errors)."""
    if rqd.is_empty:
        empty = images.get("empty_honor")
        if empty is None:
            return None
        w, h = _size_of(empty)
        return (w + 6, h + 6)
    if rqd.honor_type in ("normal", "birthday"):
        base = images.get("honor_img")
        return None if base is None else _size_of(base)
    if rqd.honor_type == "bonds":
        left, right = images.get("bonds_bg"), images.get("bonds_bg2")
        if left is None or right is None:
            return None
        return _size_of(right)
    return None


class HonorBadgeBox(Widget):
    """One honor badge (normal / birthday / bonds / empty slot) at its natural size."""

    def __init__(self, rqd: HonorRequest, images: dict[str, ImageSource | None]) -> None:
        super().__init__()
        size = honor_badge_size(rqd, images)
        assert size is not None, "HonorBadgeBox built from an unrenderable request"
        self.rqd = rqd
        self.images = images
        self.badge_size = size
        # NOTE no prefetch_image_sources here, on purpose: the Pillow path resolves lazy refs
        # while replaying Painter operations in its worker, and IRPainter keeps the same refs
        # lazy through native decode. Eager prefetch would defeat the Skia path's no-Pillow rule.

    def _get_content_size(self) -> tuple[int, int]:
        return self.badge_size

    # ---- shared pieces ----

    def _paste_overlay(
        self,
        p: Painter,
        source: ImageSource,
        pos: tuple[int, int],
        size: tuple[int, int] | None = None,
    ) -> None:
        """Honor's legacy mask-paste, kept explicit instead of relying on generic IR paste."""

        resolved_size = _size_of(source) if size is None else size
        p.paste_resized_clipped(
            source,
            pos,
            resolved_size,
            (0, 0, *self.badge_size),
            blend="paste_lerp",
        )

    def _add_frame(self, p: Painter) -> None:
        frame = self.images.get("frame_img")
        if frame is None:
            return
        self._paste_overlay(p, frame, (8, 0) if self.rqd.honor_rarity == "low" else (0, 0))

    def _add_unique_levels(self, p: Painter, level: int) -> None:
        """Birthday honors: ``level`` icons of ``frame_degree_level_{rarity}``, centred on the bottom."""

        if self.rqd.honor_type != "birthday":
            return
        icon = self.images.get("frame_degree_level_img")
        if icon is None or level <= 0:
            return
        w, h = self.badge_size
        sz = UNIQUE_LEVEL_ICON
        for i in range(level):
            self._paste_overlay(p, icon, (round(w / 2 - sz * level / 2 + i * sz), h - sz), (sz, sz))

    def _add_lv_star(self, p: Painter, level: int) -> None:
        lv_img = self.images.get("lv_img")
        lv6_img = self.images.get("lv6_img")
        x0, y0 = LEVEL_ICON_ORIGIN
        for slot, upgraded in honor_level_icon_slots(level):
            icon = lv6_img if upgraded else lv_img
            if icon is not None:
                self._paste_overlay(p, icon, (x0 + LEVEL_ICON_STEP * slot, y0))

    def _add_live_master(self, p: Painter) -> None:
        main = self.rqd.is_main_honor
        scroll_img = self.images.get("scroll_img")
        if scroll_img is not None:
            x, y, w, h = LIVE_MASTER_SCROLL_RECT_MAIN if main else LIVE_MASTER_SCROLL_RECT_SUB
            self._paste_overlay(p, scroll_img, (x, y), (w, h))
        if main:
            cx, cy = LIVE_MASTER_STAR_CENTRE
            half = LIVE_MASTER_STAR / 2
            positions = [(round(cx + dx - half), round(cy + dy - half)) for dx, dy in LIVE_MASTER_STAR_OFFSETS]
            unlit = honor_ui_sprite("live_master_honor_star_2")
            lit = honor_ui_sprite("live_master_honor_star_1")
            for pos in positions:
                self._paste_overlay(p, unlit, pos, (LIVE_MASTER_STAR, LIVE_MASTER_STAR))
            for pos in positions[: live_master_lit_star_count(int(self.rqd.honor_level or 0))]:
                self._paste_overlay(p, lit, pos, (LIVE_MASTER_STAR, LIVE_MASTER_STAR))
        self._add_live_master_count(p)

    def _add_live_master_count(self, p: Painter) -> None:
        text = str(self.rqd.fc_or_ap_level or "").strip()
        if not text.isdigit():
            return
        digits = str(int(text))
        scale = LIVE_MASTER_DIGIT_SCALE
        widths = [(13 if d == "1" else 16) * scale for d in digits]
        spacing = LIVE_MASTER_DIGIT_SPACING * scale
        total = sum(widths) + spacing * (len(digits) - 1)
        centre = LIVE_MASTER_DIGIT_CENTRE_X_MAIN if self.rqd.is_main_honor else LIVE_MASTER_DIGIT_CENTRE_X_SUB
        x = centre - total / 2
        height = round(22 * scale)
        top = round(LIVE_MASTER_DIGIT_TOP)
        for digit, width in zip(digits, widths, strict=True):
            self._paste_overlay(p, honor_ui_sprite(f"number_{digit}"), (round(x), top), (round(width), height))
            x += width + spacing

    # ---- branches ----

    def _draw_empty(self, p: Painter) -> None:
        self._paste_overlay(p, self.images["empty_honor"], (3, 3))

    def _draw_rank(self, p: Painter, group_type: str | None) -> None:
        rank_img = self.images.get("rank_img")
        if not rank_img:
            return
        if group_type == "rank_match":
            x, y, w, h = RANK_MATCH_RECT_MAIN if self.rqd.is_main_honor else RANK_MATCH_RECT_SUB
            self._paste_overlay(p, rank_img, (x, y), (w, h))
            return
        self._paste_overlay(p, rank_img, event_rank_position(_size_of(rank_img), self.rqd.is_main_honor))

    def _draw_normal_level(self, p: Painter, group_type: str | None) -> None:
        if honor_group_uses_scroll_level(group_type):
            self._add_live_master(p)
        elif group_type in ("character", "achievement"):
            self._add_lv_star(p, int(self.rqd.honor_level or 0))

    def _draw_word(self, p: Painter) -> None:
        """Honor word (honor_word/...): main slot of a ``character`` group only, native size, centred."""

        if self.rqd.honor_type != "normal" or self.rqd.group_type != "character" or not self.rqd.is_main_honor:
            return
        word = self.images.get("word_img")
        if word is None:
            return
        word_w, word_h = _size_of(word)
        badge_w, badge_h = self.badge_size
        self._paste_overlay(p, word, (int(badge_w / 2 - word_w / 2), int(badge_h / 2 - word_h / 2)))

    def _draw_medal(self, p: Painter) -> None:
        if self.rqd.honor_type != "normal":
            return
        medal = self.images.get("medal_img")
        if medal is None:
            return
        x, y, w, h = MEDAL_RECT_MAIN if self.rqd.is_main_honor else MEDAL_RECT_SUB
        self._paste_overlay(p, medal, (x, y), (w, h))

    def _draw_normal(self, p: Painter) -> None:
        rqd = self.rqd
        gtype = rqd.group_type
        base = self.images["honor_img"]
        p.paste_src(base, (0, 0))
        # UIPartsHonorImage sibling order: body, frame, rank, word, medal, levels, uniqueLevels,
        # liveMasterParts.
        self._add_frame(p)
        self._draw_rank(p, gtype)
        self._draw_word(p)
        self._draw_medal(p)
        self._draw_normal_level(p, gtype)
        self._add_unique_levels(p, int(rqd.honor_level or 0))

    def _bonds_source(self, key: str) -> ImageSource:
        source = self.images.get(key)
        if source is None and key.startswith("bonds_"):
            source = honor_ui_sprite(key)
        assert source is not None, f"bonds plan referenced an absent source: {key}"
        return source

    def _draw_bonds_op(self, p: Painter, op: FullResizeClipOp) -> None:
        p.paste_resized_clipped(
            self._bonds_source(op.source_key),
            op.destination_offset,
            op.full_resize_size,
            op.destination_clip,
            blend=op.blend,
            sampling=op.sampling,
            tint=None if op.tint is None else ImageTint(op.tint.color, op.tint.mode),
        )

    def _push_bonds_mask(self, p: Painter, mask: BondsMaskPlan) -> None:
        p.push_mask(self._bonds_source(mask.source_key), mask.destination_offset, mask.full_resize_size)

    def _draw_game_bonds(
        self,
        p: Painter,
        left_color: tuple[int, int, int, int],
        right_color: tuple[int, int, int, int],
    ) -> None:
        rqd = self.rqd

        def size_of(key: str) -> tuple[int, int] | None:
            source = self.images.get(key)
            return None if source is None else _size_of(source)

        plan = build_game_bonds_honor_plan(
            is_main_honor=rqd.is_main_honor,
            left_color=left_color,
            right_color=right_color,
            chara_icon_1_size=size_of("chara_icon_1"),
            chara_icon_2_size=size_of("chara_icon_2"),
            honor_rarity=str(rqd.honor_rarity or ""),
            honor_level=int(rqd.honor_level or 0),
            frame_size=size_of("frame_img"),
            word_size=size_of("word_img") if rqd.is_main_honor else None,
            level_icon_size=size_of("lv_img"),
            level6_icon_size=size_of("lv6_img"),
        )
        for op in plan.background_ops:
            self._draw_bonds_op(p, op)
        self._push_bonds_mask(p, plan.outer_mask)
        for group in plan.character_groups:
            if group.mask is not None:
                self._push_bonds_mask(p, group.mask)
            self._draw_bonds_op(p, group.op)
            if group.mask is not None:
                p.pop_mask()
        p.pop_mask()
        for op in plan.post_mask_ops:
            self._draw_bonds_op(p, op)

    def _draw_bonds(self, p: Painter) -> None:
        rqd = self.rqd
        left_color = bonds_unit_color(rqd.bonds_color, rqd.bonds_bg_path)
        right_color = bonds_unit_color(rqd.bonds_color2, rqd.bonds_bg_path2)
        if left_color is not None and right_color is not None:
            self._draw_game_bonds(p, left_color, right_color)
            return
        c1_src = self.images.get("chara_icon_1")
        c2_src = self.images.get("chara_icon_2")
        mask_img = self.images.get("mask_img")
        plan = build_bonds_honor_plan(
            left_background_size=_size_of(self.images["bonds_bg"]),
            right_background_size=_size_of(self.images["bonds_bg2"]),
            chara_icon_1_size=None if c1_src is None else _size_of(c1_src),
            chara_icon_2_size=None if c2_src is None else _size_of(c2_src),
            is_main_honor=rqd.is_main_honor,
            honor_rarity=str(rqd.honor_rarity or ""),
            honor_level=int(rqd.honor_level or 0),
            mask_size=None if mask_img is None else _size_of(mask_img),
            frame_size=None if self.images.get("frame_img") is None else _size_of(self.images["frame_img"]),
            word_size=None if self.images.get("word_img") is None else _size_of(self.images["word_img"]),
            level_icon_size=None if self.images.get("lv_img") is None else _size_of(self.images["lv_img"]),
            level6_icon_size=None if self.images.get("lv6_img") is None else _size_of(self.images["lv6_img"]),
        )
        if plan.mask is not None:
            assert mask_img is not None
            p.push_mask(mask_img, plan.mask.destination_offset, plan.mask.full_resize_size)
        for op in plan.masked_ops:
            self._draw_bonds_op(p, op)
        if plan.mask is not None:
            p.pop_mask()
        for op in plan.post_mask_ops:
            self._draw_bonds_op(p, op)

    def _draw_content(self, p: Painter) -> None:
        if self.rqd.is_empty:
            self._draw_empty(p)
        elif self.rqd.honor_type in ("normal", "birthday"):
            self._draw_normal(p)
        elif self.rqd.honor_type == "bonds":
            self._draw_bonds(p)


def build_honor_badge_canvas(rqd: HonorRequest, images: dict[str, ImageSource | None]) -> Canvas | None:
    """The badge as a standalone ``Canvas``, or ``None`` when the request is not renderable.

    Both backends consume this: ``drawer.compose_full_honor_image`` renders it with Pillow, and
    ``honor.skia.try_render_full_honor_payload`` splices its IR under the watermark footer.
    """
    if honor_badge_size(rqd, images) is None:
        return None
    with Canvas() as canvas:
        HonorBadgeBox(rqd, images)
    return canvas
