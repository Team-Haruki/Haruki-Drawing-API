"""The ``rich`` layout of the player-centred sk pages (query, check room).

The classic layout lists each player as lines of text. This one draws a player the way the game's
ranking list does: one horizontal row with the rank, the leader card thumbnail, the name, the honor
plates and the score, framed by the player's frame laid over the row as a horizontal player cell.

Everything shown beyond name and score comes from ``RankInfo.profile``, which is optional per player:
a row without it keeps the rank, name and score. ``layout`` on the request picks this layout; the
drawer keeps the classic one for every other value.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
import logging
import math

from src.sekai.base.draw import BG_PADDING, SEKAI_BLUE_BG, add_request_watermark, roundrect_bg
from src.sekai.base.font_metrics import get_layout_font
from src.sekai.base.image_source import MissingImageRef
from src.sekai.base.paint_types import Color
from src.sekai.base.plot import (
    Canvas,
    CanvasImageBox,
    Grid,
    HSplit,
    ImageBox,
    RoundClipFrame,
    RoundRectBg,
    Spacer,
    TextBox,
    TextStyle,
    VSplit,
    Widget,
)
from src.sekai.base.text_layout import get_text_size, ink_centered_text_offset_y
from src.sekai.base.timezone import datetime_from_millis, request_now
from src.sekai.base.utils import ImageSource, get_asset_image_ref, get_readable_datetime, truncate
from src.sekai.honor.drawer import build_full_honor_cache_key, build_honor_badge_canvas_from_request
from src.sekai.profile.drawer import (
    CardFullThumbnailBox,
    CardFullThumbnailLayers,
    get_card_full_thumbnail_layers,
    wrap_with_player_frame,
)
from src.settings import ASSETS_BASE_DIR, DEFAULT_BOLD_FONT, DEFAULT_FONT, DEFAULT_HEAVY_FONT

from .model import SK_LAYOUT_RICH, CFRequest, RankInfo, SKRequest
from .trace_spec import event_title, score_text

logger = logging.getLogger(__name__)

PAGE_W = 680
PANEL_PAD = 12
INNER_W = PAGE_W - 2 * PANEL_PAD

ROW_H = 92
ROW_PAD_X = 14
ROW_SEP = 12
# the narrowest rank and score columns; a page widens them to its widest rank and score
RANK_W = 60
RANK_CHIP_PAD = (6, 4)
AVATAR = 64
SCORE_W = 156
TEXT_PAD_X = 2  # TextBox's default horizontal padding
HONOR_H = 30
HONOR_SEP = 4
HONOR_LIMIT = 3
ACCENT_W = 6
# rows carry frame ornaments that reach past the row box, so neighbours keep this much air
ROW_GAP = 14

INK: Color = (40, 44, 64, 255)
INK_SOFT: Color = (70, 74, 92, 255)
DIM: Color = (120, 120, 130, 255)
WELL: Color = (255, 255, 255, 190)
WELL_SOFT: Color = (255, 255, 255, 120)
ROW_FILL: Color = (255, 255, 255, 215)
CHIP_SLATE: Color = (60, 64, 80, 235)
CHIP_GREEN: Color = (52, 168, 96, 255)
CHIP_RED: Color = (222, 72, 92, 255)
CHIP_GREY: Color = (140, 144, 156, 255)
ACCENT_BLUE: Color = (58, 140, 220, 255)
RANK_FILLS: dict[int, Color] = {1: (232, 170, 40, 255), 2: (150, 158, 176, 255), 3: (196, 120, 70, 255)}

CHIP_STYLE = TextStyle(font=DEFAULT_BOLD_FONT, size=13, color=(255, 255, 255, 255))
RANK_STYLE = TextStyle(font=DEFAULT_HEAVY_FONT, size=20, color=(255, 255, 255, 255))
NAME_STYLE = TextStyle(font=DEFAULT_BOLD_FONT, size=20, color=INK)
SCORE_STYLE = TextStyle(font=DEFAULT_HEAVY_FONT, size=24, color=INK)
CAPTION_STYLE = TextStyle(font=DEFAULT_FONT, size=13, color=DIM)
TITLE_STYLE = TextStyle(font=DEFAULT_BOLD_FONT, size=20, color=INK)
KPI_LABEL_STYLE = TextStyle(font=DEFAULT_FONT, size=13, color=DIM)
KPI_VALUE_STYLE = TextStyle(font=DEFAULT_HEAVY_FONT, size=22, color=INK)
NEIGHBOUR_SCORE_STYLE = TextStyle(font=DEFAULT_BOLD_FONT, size=18, color=INK)


def is_rich_layout(rqd) -> bool:
    return str(getattr(rqd, "layout", None) or "").strip().lower() == SK_LAYOUT_RICH


@dataclass(slots=True)
class _RowAssets:
    """What a player's row draws besides text; every part is optional."""

    avatar: CardFullThumbnailLayers | ImageSource | None = None  # composed card thumbnail, else the bare card art
    honors: list[tuple[Canvas, str]] = field(default_factory=list)  # (badge canvas, fragment cache key)
    frame_paths: object | None = None


async def _load_row_assets(rank: RankInfo) -> _RowAssets:
    return await load_profile_assets(getattr(rank, "profile", None))


async def load_profile_assets(profile) -> _RowAssets:
    """The drawable parts of a ``RankPlayerProfile``; an absent profile gives a row with text only."""
    if profile is None:
        return _RowAssets()
    assets = _RowAssets(frame_paths=profile.frame_paths)
    honors = profile.honors[:HONOR_LIMIT]
    results = await asyncio.gather(
        _load_leader(profile),
        *[build_honor_badge_canvas_from_request(honor) for honor in honors],
        return_exceptions=True,
    )
    avatar, results = results[0], results[1:]
    if isinstance(avatar, Exception):
        logger.warning("skip broken leader card asset in sk row: %s", avatar)
    else:
        assets.avatar = avatar
    for honor, canvas in zip(honors, results, strict=True):
        # a broken honor asset drops that plate, not the row
        if isinstance(canvas, Exception) or canvas is None:
            if isinstance(canvas, Exception):
                logger.warning("skip broken honor asset in sk row: %s", canvas)
            continue
        try:
            assets.honors.append((canvas, build_full_honor_cache_key(honor)))
        except Exception as exc:
            logger.warning("skip honor with an invalid composed-cache key: %s", exc)
    return assets


async def _load_leader(profile) -> CardFullThumbnailLayers | ImageSource | None:
    """The leader card as the card list draws it (frame, attribute, stars, level); the bare card art
    when the caller sent only that."""
    leader_card = getattr(profile, "leader_card", None)
    if leader_card is not None:
        try:
            layers = await get_card_full_thumbnail_layers(leader_card)
        except Exception as exc:
            if not profile.leader_image_path:
                raise
            logger.warning("draw the bare leader card art, the composed thumbnail failed: %s", exc)
        else:
            # a missing card art loads as a placeholder rather than raising
            if not isinstance(layers.base, MissingImageRef) or not profile.leader_image_path:
                return layers
            logger.warning("draw the bare leader card art, the composed thumbnail has no card art")
    if profile.leader_image_path:
        return await get_asset_image_ref(ASSETS_BASE_DIR, profile.leader_image_path)
    return None


def _chip(text: str, fill: Color, *, style: TextStyle = CHIP_STYLE, radius: int = 9, padding=(8, 3)) -> TextBox:
    offset_y = ink_centered_text_offset_y(style.font, style.size, text, style.size)
    return (
        TextBox(text, style)
        .set_padding(padding)
        .set_text_offset((0, offset_y))
        .set_bg(RoundRectBg(fill, radius, blur_glass=False))
    )


def _rank_text(rank: int) -> str:
    return f"{rank:,}"


@dataclass(frozen=True, slots=True)
class _RowColumns:
    """The rank and score column widths the rows of one page share."""

    rank_w: int = RANK_W
    score_w: int = SCORE_W


def _text_w(style: TextStyle, text: str) -> int:
    return math.ceil(get_text_size(get_layout_font(style.font, style.size), text)[0])


def _row_score_text(rank: RankInfo) -> str:
    return score_text(rank.score) if rank.score is not None else "-"


def _row_columns(ranks: Iterable[RankInfo]) -> _RowColumns:
    """Columns wide enough for every rank, score and time caption the rows will show.

    The rank chip and the score column have fixed widths so a page's rows line up; a 1 亿+ score or a
    4-digit rank does not fit the narrowest ones, and an overflowing score fails the whole render."""
    rank_w, score_w = RANK_W, SCORE_W
    for rank in ranks:
        rank_w = max(rank_w, _text_w(RANK_STYLE, _rank_text(rank.rank)) + 2 * RANK_CHIP_PAD[0])
        score_w = max(
            score_w,
            _text_w(SCORE_STYLE, _row_score_text(rank)) + 2 * TEXT_PAD_X,
            _text_w(CAPTION_STYLE, _relative_time(rank.time)) + 2 * TEXT_PAD_X,
        )
    return _RowColumns(rank_w, score_w)


def _relative_time(value: datetime | None) -> str:
    if value is None:
        return "-"
    return get_readable_datetime(value, show_original_time=False, use_en_unit=False)


def _fitting_honors(honors: list[tuple[Canvas, str]], width: int) -> list[tuple[Canvas, str]]:
    """The leading honor plates that fit ``width`` at the row's plate height."""
    fitting: list[tuple[Canvas, str]] = []
    used = 0
    for canvas, cache_key in honors:
        natural_w, natural_h = canvas._get_self_size()
        plate_w = max(1, round(natural_w * HONOR_H / max(1, natural_h)))
        if used + plate_w > width:
            break
        fitting.append((canvas, cache_key))
        used += plate_w + HONOR_SEP
    return fitting


async def _player_row(
    rank: RankInfo,
    assets: _RowAssets,
    *,
    width: int,
    caption: str | None = None,
    accent: Color | None = None,
    columns: _RowColumns | None = None,
) -> Widget:
    """One player as a ranking-list row; returns the widget that sits in the parent (the frame wrapper when framed).

    ``accent`` adds a colour bar before the rank, for pages that key players by colour (a trace chart).
    ``columns`` are the page's shared column widths; without it the row sizes them for itself."""
    columns = columns or _row_columns([rank])
    has_avatar = assets.avatar is not None
    text_w = (
        width
        - 2 * ROW_PAD_X
        - columns.rank_w
        - columns.score_w
        - (AVATAR + ROW_SEP if has_avatar else 0)
        - (ACCENT_W + ROW_SEP if accent is not None else 0)
        - 2 * ROW_SEP
    )
    honors = _fitting_honors(assets.honors, text_w)
    with (
        HSplit()
        .set_size((width, ROW_H))
        .set_padding((ROW_PAD_X, 0))
        .set_sep(ROW_SEP)
        .set_content_align("l")
        .set_item_align("c")
        .set_bg(RoundRectBg(ROW_FILL, 14, blur_glass=False)) as row
    ):
        if accent is not None:
            Spacer(w=ACCENT_W, h=ROW_H - 36).set_bg(RoundRectBg(accent, 3, blur_glass=False))
        _chip(
            _rank_text(rank.rank),
            RANK_FILLS.get(rank.rank, CHIP_SLATE),
            style=RANK_STYLE,
            radius=12,
            padding=RANK_CHIP_PAD,
        ).set_w(columns.rank_w).set_content_align("c")
        if isinstance(assets.avatar, CardFullThumbnailLayers):
            CardFullThumbnailBox(assets.avatar, size=(AVATAR, AVATAR), image_size_mode="fill")
        elif has_avatar:
            with RoundClipFrame(12).set_size((AVATAR, AVATAR)).set_content_align("c"):
                ImageBox(assets.avatar, size=(AVATAR, AVATAR), image_size_mode="fill")
        with VSplit().set_w(text_w).set_content_align("l").set_item_align("l").set_sep(6):
            TextBox(truncate(rank.name, 40), NAME_STYLE, overflow="clip").set_w(text_w)
            if honors:
                with HSplit().set_content_align("l").set_item_align("c").set_sep(HONOR_SEP):
                    for canvas, cache_key in honors:
                        CanvasImageBox(
                            canvas,
                            size=(None, HONOR_H),
                            sampling="catmull_rom",
                            cache_key=cache_key,
                            require_asset_backed=True,
                            skip_on_error=True,
                        )
        with VSplit().set_w(columns.score_w).set_content_align("r").set_item_align("r").set_sep(2):
            TextBox(_row_score_text(rank), SCORE_STYLE)
            if caption:
                TextBox(caption, CAPTION_STYLE)
    if assets.frame_paths is not None:
        return await wrap_with_player_frame(row, assets.frame_paths, cell="horizontal")
    return row


def _panel(sep: int = 10, *, width: int = PAGE_W, bg: bool = True) -> VSplit:
    """A page panel. ``bg=False`` leaves the background to a parent that gives every item one."""
    panel = VSplit().set_w(width).set_content_align("lt").set_item_align("lt").set_sep(sep).set_padding(PANEL_PAD)
    return panel.set_bg(roundrect_bg(alpha=80)) if bg else panel


def _event_header(region: str, event_id: int, title: str, region_label, countdown: str, ended: bool, icon) -> None:
    with _panel():
        with HSplit().set_w(INNER_W).set_content_align("l").set_item_align("c").set_sep(10):
            Spacer(w=6, h=30).set_bg(RoundRectBg(ACCENT_BLUE, 3, blur_glass=False))
            icon_w = 46 + 10 if icon is not None else 0
            with VSplit().set_w(INNER_W - 16 - icon_w).set_content_align("lt").set_item_align("lt").set_sep(4):
                TextBox(event_title(region, event_id, truncate(title, 28), region_label), TITLE_STYLE, overflow="clip")
                _chip(countdown, CHIP_GREY if ended else CHIP_GREEN)
            if icon is not None:
                ImageBox(icon, size=(None, 46), use_alpha_blend=True)


def _neighbour(arrow: str, other: RankInfo, gap: int, verb: str, fill: Color, width: int) -> None:
    with (
        HSplit()
        .set_w(width)
        .set_content_align("l")
        .set_item_align("c")
        .set_sep(8)
        .set_padding((10, 7))
        .set_bg(RoundRectBg((*fill[:3], 30), 10, blur_glass=False))
    ):
        _chip(f"{arrow} {_rank_text(other.rank)}", fill)
        with VSplit().set_content_align("lt").set_item_align("lt").set_sep(0):
            TextBox(score_text(other.score), NEIGHBOUR_SCORE_STYLE)
            TextBox(f"{verb} {score_text(gap)}", CAPTION_STYLE.replace(font=DEFAULT_BOLD_FONT, color=fill))


def _neighbours(rank: RankInfo, prev: RankInfo | None, nxt: RankInfo | None, width: int) -> None:
    """The ranks just above and below: their score and the gap to this player."""
    shown = [item for item in (prev, nxt) if item is not None and item.score is not None]
    if not shown or rank.score is None:
        return
    cell_w = (width - 8 * (len(shown) - 1)) // len(shown)
    with HSplit().set_content_align("l").set_item_align("c").set_sep(8):
        if prev in shown:
            _neighbour("↑", prev, prev.score - rank.score, "还差", CHIP_RED, cell_w)
        if nxt in shown:
            _neighbour("↓", nxt, rank.score - nxt.score, "领先", CHIP_GREEN, cell_w)


def _kpi(label: str, value: str, width: int, color: Color = INK) -> None:
    with (
        VSplit()
        .set_w(width)
        .set_content_align("lt")
        .set_item_align("lt")
        .set_sep(1)
        .set_padding((10, 7))
        .set_bg(RoundRectBg(WELL_SOFT, 10, blur_glass=False))
    ):
        TextBox(label, KPI_LABEL_STYLE)
        TextBox(value, KPI_VALUE_STYLE.replace(color=color))


def _check_room_metrics(rank: RankInfo, width: int, *, cols: int) -> None:
    """The check-room figures the tracker has for this player; a figure it lacks is left out."""
    cells: list[tuple[str, str, Color]] = []
    if rank.speed is not None:
        cells.append(("时速", score_text(rank.speed), ACCENT_BLUE))
    if rank.min20_times_3_speed is not None:
        cells.append(("20min×3 时速", score_text(rank.min20_times_3_speed), ACCENT_BLUE))
    if rank.hour_round is not None:
        cells.append(("本小时周回数", f"{rank.hour_round}", INK))
    if rank.average_pt is not None:
        rounds = rank.average_round if rank.average_round is not None else 10
        cells.append((f"近 {rounds} 次平均 PT", f"{rank.average_pt:,}", INK))
    if rank.latest_pt is not None:
        cells.append(("最近一次 PT", f"{rank.latest_pt:,}", INK))
    if rank.record_start_at is not None:
        cells.append(("数据开始于", _relative_time(rank.record_start_at), INK))
    if not cells:
        return
    cell_w = (width - 8 * (cols - 1)) // cols
    with Grid(col_count=cols).set_content_align("lt").set_item_align("lt").set_sep(h_sep=8, v_sep=8):
        for label, value, color in cells:
            _kpi(label, value, cell_w, color)


async def build_rich_sk_canvas(rqd: SKRequest) -> Canvas:
    """The ranking query in the rich layout: one row per queried rank."""
    from .drawer import _time_to_event_end_text  # shared caller-label text; the drawer imports this module

    event_end = datetime_from_millis(rqd.aggregate_at + 1000, rqd.timezone)
    now = request_now(rqd.timezone)
    ranks = sorted(rqd.ranks, key=lambda item: item.rank)
    icon = await get_asset_image_ref(ASSETS_BASE_DIR, rqd.wl_chara_icon_path) if rqd.wl_chara_icon_path else None
    assets = await asyncio.gather(*[_load_row_assets(rank) for rank in ranks])

    with Canvas(bg=SEKAI_BLUE_BG).set_padding(BG_PADDING) as canvas:
        with VSplit().set_content_align("lt").set_item_align("lt").set_sep(12):
            _event_header(
                rqd.region,
                rqd.id,
                rqd.name,
                rqd.region_label,
                _time_to_event_end_text(rqd, event_end, now),
                event_end <= now,
                icon,
            )
            columns = _row_columns(ranks)
            with _panel(ROW_GAP):
                for rank, row_assets in zip(ranks, assets, strict=True):
                    await _player_row(
                        rank, row_assets, width=INNER_W, caption=_relative_time(rank.time), columns=columns
                    )
                if len(ranks) == 1:
                    _neighbours(ranks[0], rqd.prev_ranks, rqd.next_ranks, INNER_W)
    add_request_watermark(canvas, rqd)
    return canvas


async def build_rich_cf_canvas(rqd: CFRequest) -> Canvas:
    """The check-room page in the rich layout: each player's row with their figures underneath."""
    from .drawer import _time_to_event_end_text

    event_end = datetime_from_millis(rqd.aggregate_at + 1000, rqd.timezone)
    now = request_now(rqd.timezone)
    ranks = list(rqd.ranks)
    icon = await get_asset_image_ref(ASSETS_BASE_DIR, rqd.wl_chara_icon_path) if rqd.wl_chara_icon_path else None
    assets = await asyncio.gather(*[_load_row_assets(rank) for rank in ranks])
    single = len(ranks) == 1

    with Canvas(bg=SEKAI_BLUE_BG).set_padding(BG_PADDING) as canvas:
        with VSplit().set_content_align("lt").set_item_align("lt").set_sep(12):
            _event_header(
                rqd.region,
                rqd.eid,
                rqd.event_name,
                rqd.region_label,
                _time_to_event_end_text(rqd, event_end, now),
                event_end <= now,
                icon,
            )
            columns = _row_columns(ranks)
            for rank, row_assets in zip(ranks, assets, strict=True):
                with _panel(ROW_GAP if row_assets.frame_paths is not None else 10):
                    await _player_row(
                        rank, row_assets, width=INNER_W, caption=_relative_time(rank.time), columns=columns
                    )
                    if single:
                        _neighbours(rank, rqd.prev_rank, rqd.next_rank, INNER_W)
                    _check_room_metrics(rank, INNER_W, cols=3)
    add_request_watermark(canvas, rqd)
    return canvas


# The check-water-meter page's panels are as wide as its 24-hour heat grid (30 px cells, 1 px gaps,
# 16 px padding); the rich player panel takes the same width so the page keeps one column.
CSB_PANEL_W = 2 * 16 + 24 * 30 + 23
TRACE_PRIMARY_ACCENT: Color = (65, 105, 225, 255)  # the chart's royalblue series
TRACE_SECONDARY_ACCENT: Color = (255, 69, 0, 255)  # the chart's orangered series


async def draw_csb_player_panel(
    latest: RankInfo, assets: _RowAssets, *, rounds: int, stop_count: int, stop_total: str | None
) -> None:
    """The traced player as a ranking row, with what the trace adds up to underneath.

    Drawn inside the page's own column, which gives every item its background."""
    inner_w = CSB_PANEL_W - 2 * PANEL_PAD
    with _panel(ROW_GAP if assets.frame_paths is not None else 10, width=CSB_PANEL_W, bg=False):
        await _player_row(latest, assets, width=inner_w, caption=_relative_time(latest.time))
        cell_w = (inner_w - 2 * 8) // 3
        with Grid(col_count=3).set_content_align("lt").set_item_align("lt").set_sep(h_sep=8, v_sep=8):
            _kpi("累计周回数", f"{rounds:,}", cell_w, ACCENT_BLUE)
            _kpi("停车次数", f"{stop_count}", cell_w)
            _kpi("停车总时长", stop_total or "-", cell_w)


async def load_player_trace_rows(rqd) -> list[tuple[RankInfo, _RowAssets, Color]]:
    """The latest point of each traced player with their profile assets and chart colour.

    Points are picked as ``build_player_trace_spec`` picks them (top 100 only, the last by time), so a row
    shows the point its chart line ends on, and a player the chart leaves out gets no row."""
    players = []
    for ranks, profile, accent in (
        (rqd.ranks, getattr(rqd, "profile", None), TRACE_PRIMARY_ACCENT),
        (getattr(rqd, "ranks2", None) or (), getattr(rqd, "profile2", None), TRACE_SECONDARY_ACCENT),
    ):
        charted = sorted((item for item in ranks if item.rank <= 100), key=lambda item: item.time)
        if charted:
            players.append((charted[-1], profile, accent))
    assets = await asyncio.gather(*[load_profile_assets(profile) for _, profile, _ in players])
    return [(latest, row_assets, accent) for (latest, _, accent), row_assets in zip(players, assets, strict=True)]


async def draw_player_trace_rows(rows: list[tuple[RankInfo, _RowAssets, Color]], width: int) -> None:
    """The traced players as ranking rows above the chart, each marked with its line's colour."""
    columns = _row_columns(latest for latest, _, _ in rows)
    with _panel(ROW_GAP, width=width):
        for latest, assets, accent in rows:
            await _player_row(
                latest,
                assets,
                width=width - 2 * PANEL_PAD,
                caption=_relative_time(latest.time),
                accent=accent,
                columns=columns,
            )
