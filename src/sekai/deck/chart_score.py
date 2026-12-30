"""谱面精算 and 微操 on the deck recommendation page.

Everything here is drawn only when the request carries ``chart_scoring``; without it every function returns
nothing, so the page is pixel-identical to the one before these fields existed.

What decides the wording is the request's raw data, never caller text: ``exact`` picks 谱面精算 over
按谱面估算, a deck's own ``chart_score`` says whether that deck was scored from the chart at all, and a micro
point's ``note_type`` key picks its Chinese name.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.sekai.base.chrome import (
    AMBER,
    BLUE,
    DIM,
    GREEN,
    GREY,
    INK,
    NOTE_STYLE,
    RED,
    TEXT,
    Color,
    alpha,
    chip,
    fit_style,
    fitted,
    ink,
    mix,
    panel,
    section_header,
    soft_chip,
    text_w,
)
from src.sekai.base.plot import FillBg, Frame, HSplit, RoundRectBg, Spacer, TextBox, TextStyle, VSplit
from src.settings import DEFAULT_BOLD_FONT, DEFAULT_FONT

if TYPE_CHECKING:
    from .model import DeckChartMicroPoint, DeckChartScore, DeckData, DeckRequest

# Everything that comes from the chart wears this teal, apart from each page's own accent.
CHART_ACCENT: Color = (18, 152, 146, 255)
_EARLY: Color = BLUE
_LATE: Color = (142, 94, 190, 255)
_CRITICAL: Color = (200, 138, 0, 255)
_INSET_FILL: Color = (240, 241, 247, 255)

# Nine charts in ten have at most six points and none has more than fifteen; ten (two columns of five)
# keep at least 84 % of any song's gain.
MICRO_POINT_CAP = 10

_MODE_LABELS = {"exact": "谱面精算", "estimate": "按谱面估算"}
_NOT_CHART_LABEL = "未用谱面"

# note_type keys of the deck library's chart scorer. A key this table does not know is drawn as it is.
_NOTE_NAMES = {
    "normal": "单点",
    "flick": "滑键",
    "long": "长条起点",
    "long_end": "长条终点",
    "long_end_flick": "长条终点滑键",
    "friction": "擦键",
    "friction_flick": "擦键滑键",
    "friction_long": "擦键长条起点",
    "friction_long_end": "擦键长条终点",
}
_NOTE_FALLBACK = "音符"

_LEADER_SKILL_INDEX = 5
_ORDER_LABELS = {"average": "平均顺序", "specific": "指定顺序"}


# ---------------------------------------------------------------------------
# What the request says
# ---------------------------------------------------------------------------


def chart_mode(rqd: DeckRequest, deck: DeckData) -> str | None:
    """``exact`` / ``estimate`` for a deck scored from the chart, ``None`` for one scored the old way."""
    if rqd.chart_scoring is None or deck.chart_score is None:
        return None
    return "exact" if rqd.chart_scoring.exact else "estimate"


def chart_coverage(rqd: DeckRequest) -> str:
    """``all`` / ``some`` / ``none``: how many of the request's decks were scored from the chart."""
    if rqd.chart_scoring is None or not rqd.deck_data:
        return "none"
    scored = sum(1 for deck in rqd.deck_data if deck.chart_score is not None)
    if scored == 0:
        return "none"
    return "all" if scored == len(rqd.deck_data) else "some"


def micro_timing_on(rqd: DeckRequest) -> bool:
    return rqd.chart_scoring is not None and rqd.chart_scoring.micro is not None


def note_type_name(note_type: str) -> str:
    key = (note_type or "").strip()
    return _NOTE_NAMES.get(key.lower()) or key or _NOTE_FALLBACK


def skill_label(skill_index: int) -> str:
    """技能 1–5 in order of activation; the sixth is the leader's second activation."""
    return "队长" if skill_index >= _LEADER_SKILL_INDEX else f"技能 {skill_index + 1}"


def format_song_time(seconds: float) -> str:
    """``m:ss.s``, rounded to tenths before splitting so 59.96 reads 1:00.0."""
    tenths = max(0, round(seconds * 10))
    return f"{tenths // 600}:{tenths % 600 // 10:02d}.{tenths % 10}"


def format_trimmed(value: float, digits: int = 1) -> str:
    text = f"{value:.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def format_aim(aim_ms: float) -> tuple[str, Color]:
    """早 / 晚 by whole milliseconds, with its colour."""
    ms = round(abs(aim_ms))
    if ms == 0:
        return "准点", TEXT
    return (f"早 {ms} ms", _EARLY) if aim_ms < 0 else (f"晚 {ms} ms", _LATE)


def format_rate(rate: float) -> tuple[str, Color]:
    percent = round(rate * 100)
    return f"{percent}%", GREEN if percent >= 80 else AMBER if percent >= 50 else RED


def select_micro_points(
    points: list[DeckChartMicroPoint], cap: int = MICRO_POINT_CAP
) -> tuple[list[DeckChartMicroPoint], int]:
    """The ``cap`` points with the highest ``skill_score``, in song order, and how many were left out.

    ``skill_score`` is a score coefficient, not points (the gain also depends on the deck), so it only ranks."""
    ranked = sorted(points, key=lambda p: (-p.skill_score, -p.success_rate, p.time))[:cap]
    shown = sorted(ranked, key=lambda p: (p.time, p.skill_index))
    return shown, len(points) - len(shown)


def micro_setting_texts(rqd: DeckRequest) -> list[str]:
    """The assumption behind the micro-timing numbers, as chips of the 计算设置 row."""
    scoring = rqd.chart_scoring
    if scoring is None or scoring.micro is None:
        return []
    micro = scoring.micro
    if micro.success_rate is not None:
        texts = [f"微操：每处成功率 {format_trimmed(micro.success_rate * 100)}%"]
    else:
        parts = [f"{format_trimmed(micro.fps, 2)} 帧", f"打击误差 ±{format_trimmed(micro.hit_sigma_ms)} ms"]
        if round(abs(micro.hit_bias_ms), 1) > 0:
            direction = "早" if micro.hit_bias_ms < 0 else "晚"
            parts.append(f"习惯偏{direction} {format_trimmed(abs(micro.hit_bias_ms))} ms")
        texts = [f"微操：{' · '.join(parts)}"]
    if scoring.room_owner:
        texts.append("按房主计算")
    return texts


def chart_note_texts(rqd: DeckRequest) -> list[str]:
    """Footnotes that say how to read the chart numbers."""
    coverage = chart_coverage(rqd)
    if coverage == "none":
        return []
    scoring = rqd.chart_scoring
    if scoring.exact:
        texts = ["谱面精算：按歌曲的实际谱面逐个音符计算，全部按 PERFECT 计，分数精确到个位"]
    else:
        texts = ["按谱面估算：用歌曲的实际谱面计算；多人和自动 Live 的分数还受其他人和判定影响，仍是估计值"]
    if coverage == "some":
        texts.append(f"标着“{_NOT_CHART_LABEL}”的结果没有可用的谱面，仍按原来的方式估算")
    if scoring.micro is not None:
        texts.append(
            "微操：技能开始前一点的音符故意晚打，技能结束后一点的音符故意早打，让它们算进技能里（仍是 PERFECT）；"
            "结果已按成功率计入微操收益"
        )
        if scoring.room_owner:
            texts.append("微操按你是房主计算：不是房主时，技能会晚一点才开始，这些打法只对房主有效")
    return texts


# ---------------------------------------------------------------------------
# Result panel: section chip, per-deck tag, hero strip, row range
# ---------------------------------------------------------------------------


def results_header_chips(rqd: DeckRequest) -> tuple[list[tuple[str, Color]], list[tuple[str, Color]]]:
    """Solid and soft chips for the 推荐卡组 header, when every deck was scored from the chart.

    Exact is a solid chip and an estimate a soft one, so the two cannot be mistaken for each other."""
    if chart_coverage(rqd) != "all":
        return [], []
    if rqd.chart_scoring.exact:
        return [(_MODE_LABELS["exact"], CHART_ACCENT)], []
    return [], [(_MODE_LABELS["estimate"], CHART_ACCENT)]


def draw_deck_chart_tag(rqd: DeckRequest, deck: DeckData, *, size: int, padding=(5, 1), radius: int = 6) -> None:
    """Per-deck source tag, drawn only when the picture mixes chart-scored and old-way results."""
    if chart_coverage(rqd) != "some":
        return
    mode = chart_mode(rqd, deck)
    if mode is None:
        style = TextStyle(font=DEFAULT_BOLD_FONT, size=size, color=DIM)
        chip(_NOT_CHART_LABEL, alpha(GREY, 36), style=style, radius=radius, padding=padding)
    elif mode == "exact":
        style = TextStyle(font=DEFAULT_BOLD_FONT, size=size, color=(255, 255, 255, 255))
        chip(_MODE_LABELS[mode], CHART_ACCENT, style=style, radius=radius, padding=padding)
    else:
        soft_chip(_MODE_LABELS[mode], CHART_ACCENT, size=size, radius=radius, padding=padding, alpha=40)


def _order_cells(rqd: DeckRequest, score: DeckChartScore) -> list[tuple[str, int, bool]]:
    """(label, value, is the requested strategy) from worst to best skill order."""
    low, high = score.score_min, score.score_max
    if low == high == score.score:
        return [("任意顺序", score.score, True)]
    strategy = (rqd.skill_order_choose_strategy or "").strip().lower()
    if score.score == high and strategy not in {"min", "average", "specific"}:
        return [("最差顺序", low, False), ("最优顺序", high, True)]
    if score.score == low and strategy not in {"max", "average", "specific"}:
        return [("最差顺序", low, True), ("最优顺序", high, False)]
    middle = _ORDER_LABELS.get(strategy, "当前顺序")
    return [("最差顺序", low, False), (middle, score.score, True), ("最优顺序", high, False)]


def _hero_cells(rqd: DeckRequest, score: DeckChartScore) -> list[list[tuple[str, int, bool]]]:
    """Cell groups of the hero strip; exactly one cell is the number the result is ranked by."""
    order = _order_cells(rqd, score)
    if not micro_timing_on(rqd) or score.micro_score is None:
        return [order]
    micro = [("微操期望", score.micro_score, True)]
    if score.micro_score_max is not None:
        micro.append(("微操全部成功", score.micro_score_max, False))
    return [[(label, value, False) for label, value, _ in order], micro]


_STRIP_PAD = (14, 7)
_STRIP_SEP = 14
_STRIP_CELL_W = 134
_STRIP_TITLE_STYLE = TextStyle(font=DEFAULT_BOLD_FONT, size=15, color=DIM)
_STRIP_LABEL_STYLE = TextStyle(font=DEFAULT_FONT, size=13, color=DIM)
_STRIP_VALUE_STYLE = TextStyle(font=DEFAULT_BOLD_FONT, size=19, color=INK)


def _divider(height: int) -> None:
    Spacer(w=1, h=height).set_bg(FillBg(alpha(GREY, 90)))


def draw_hero_chart_strip(rqd: DeckRequest, deck: DeckData, width: int, accent: Color, *, pt_page: bool) -> None:
    """The best deck's live scores from worst to best skill order, then with micro-timing.

    On a PT page the strip is titled Live 分数 so its numbers are not read as PT. Cells are fixed-width and
    their numbers shrink to fit, so a long score never widens the tile."""
    score = deck.chart_score
    if rqd.chart_scoring is None or score is None:
        return
    groups = _hero_cells(rqd, score)
    title = "Live 分数" if pt_page else "分数"
    title_w = text_w(_STRIP_TITLE_STYLE, title) + 4
    cell_count = sum(len(group) for group in groups)
    dividers = len(groups)
    budget = width - 2 * _STRIP_PAD[0] - title_w - (cell_count + dividers) * _STRIP_SEP - dividers
    cell_w = max(60, min(_STRIP_CELL_W, budget // cell_count))
    with (
        HSplit()
        .set_content_align("l")
        .set_item_align("c")
        .set_sep(_STRIP_SEP)
        .set_padding(_STRIP_PAD)
        .set_bg(RoundRectBg(_INSET_FILL, 10, blur_glass=False))
    ):
        ink(TextBox(title, _STRIP_TITLE_STYLE))
        for group in groups:
            _divider(30)
            for label, value, current in group:
                color = mix(accent, INK, 0.12) if current else INK
                with VSplit().set_w(cell_w).set_content_align("lt").set_item_align("lt").set_sep(1).set_padding(0):
                    TextBox(label, _STRIP_LABEL_STYLE)
                    fitted(f"{value:,}", _STRIP_VALUE_STYLE.replace(color=color), cell_w, align="l", min_size=9)


_ROW_RANGE_STYLE = TextStyle(font=DEFAULT_FONT, size=11, color=DIM)


def draw_row_chart_range(rqd: DeckRequest, deck: DeckData, width: int, *, pt_page: bool) -> None:
    """Worst and best skill order under a list row's score, on one line.

    Left out where it would clutter: on PT pages (a live score under a PT number would be mistaken for it)
    and in columns too narrow for the line (music comparisons). With micro-timing on, the row's own number
    includes the micro gain, so the line says that the range does not."""
    score = deck.chart_score
    if rqd.chart_scoring is None or score is None or pt_page or score.score_min == score.score_max:
        return
    if micro_timing_on(rqd) and score.micro_score is not None:
        line = f"不微操 {score.score_min:,} ~ {score.score_max:,}"
    elif score.score == score.score_max:  # the row's own number is the best order: only the worst is news
        line = f"最差顺序 {score.score_min:,}"
    elif score.score == score.score_min:
        line = f"最优顺序 {score.score_max:,}"
    else:
        line = f"最差 {score.score_min:,} · 最优 {score.score_max:,}"
    if text_w(_ROW_RANGE_STYLE, line) + 4 <= width:
        fitted(line, _ROW_RANGE_STYLE, width, min_size=8)


# ---------------------------------------------------------------------------
# Micro points panel
# ---------------------------------------------------------------------------

_POINT_GAP = 12
_POINT_PAD = (12, 5)
_POINT_SEP = 10
_POINT_TIME_W = 70
_POINT_SKILL_W = 62
_POINT_AIM_W = 84
_POINT_RATE_W = 52
_POINT_HEAD_STYLE = TextStyle(font=DEFAULT_BOLD_FONT, size=14, color=DIM)
_POINT_TIME_STYLE = TextStyle(font=DEFAULT_BOLD_FONT, size=17, color=INK)
_POINT_NOTE_STYLE = TextStyle(font=DEFAULT_FONT, size=15, color=TEXT)
_POINT_VALUE_STYLE = TextStyle(font=DEFAULT_BOLD_FONT, size=15, color=INK)


def _point_note_w(column_w: int) -> int:
    fixed = _POINT_TIME_W + _POINT_SKILL_W + _POINT_AIM_W + _POINT_RATE_W
    return max(60, column_w - 2 * _POINT_PAD[0] - fixed - 4 * _POINT_SEP)


def _draw_point_header(column_w: int) -> None:
    note_w = _point_note_w(column_w)
    cells = (
        ("歌曲时间", _POINT_TIME_W, "l"),
        ("技能", _POINT_SKILL_W, "l"),
        ("音符", note_w, "l"),
        ("早 / 晚", _POINT_AIM_W, "l"),
        ("成功率", _POINT_RATE_W, "r"),
    )
    with (
        HSplit()
        .set_w(column_w)
        .set_content_align("l")
        .set_item_align("c")
        .set_sep(_POINT_SEP)
        .set_padding((_POINT_PAD[0], 0))
    ):
        for label, width, align in cells:
            TextBox(label, fit_style(label, _POINT_HEAD_STYLE, width)).set_w(width).set_content_align(align)


def _draw_point_row(point: DeckChartMicroPoint, column_w: int, accent: Color) -> None:
    note_w = _point_note_w(column_w)
    aim_text, aim_color = format_aim(point.aim_ms)
    rate_text, rate_color = format_rate(point.success_rate)
    leader = point.skill_index >= _LEADER_SKILL_INDEX
    with (
        HSplit()
        .set_w(column_w)
        .set_content_align("l")
        .set_item_align("c")
        .set_sep(_POINT_SEP)
        .set_padding(_POINT_PAD)
        .set_bg(RoundRectBg((255, 255, 255, 150), 9, blur_glass=False))
    ):
        fitted(format_song_time(point.time), _POINT_TIME_STYLE, _POINT_TIME_W, align="l")
        with Frame().set_w(_POINT_SKILL_W).set_content_align("l"):
            soft_chip(skill_label(point.skill_index), accent if leader else TEXT, size=13, radius=6, padding=(5, 1))
        with HSplit().set_w(note_w).set_content_align("l").set_item_align("c").set_sep(5).set_padding(0):
            name_w = note_w
            if point.critical:
                soft_chip("黄", _CRITICAL, size=12, radius=5, padding=(4, 1), alpha=44)
                name_w -= text_w(TextStyle(font=DEFAULT_BOLD_FONT, size=12), "黄") + 8 + 5
            fitted(note_type_name(point.note_type), _POINT_NOTE_STYLE, name_w, align="l")
        fitted(aim_text, _POINT_VALUE_STYLE.replace(color=aim_color), _POINT_AIM_W, align="l")
        fitted(rate_text, _POINT_VALUE_STYLE.replace(color=rate_color), _POINT_RATE_W, align="r")


def draw_micro_points_panel(rqd: DeckRequest, width: int, pad: int) -> None:
    """The chart's micro points: where in the song, which skill, which note, how early or late, how likely.

    Drawn when micro-timing is on and the request lists the points; ``micro_points`` of ``None`` means they
    are not part of this picture (a music comparison), an empty list that the chart has none."""
    scoring = rqd.chart_scoring
    if scoring is None or scoring.micro is None or scoring.micro_points is None:
        return
    points = scoring.micro_points
    shown, hidden = select_micro_points(points)
    inner = width - 2 * pad
    if not points:
        # Two charts in three have no micro point: one line, worded as a plain fact.
        with panel(width):
            section_header("微操点", CHART_ACCENT, captions=["这首歌没有可微操的点，分数和不微操时一样"])
        return
    caption = f"只列出收益最高的 {len(shown)} 处，还有 {hidden} 处没有列出" if hidden else ""
    with panel(width):
        section_header("微操点", CHART_ACCENT, chips=[(f"{len(points)} 处", CHART_ACCENT)], captions=[caption])
        column_w = (inner - _POINT_GAP) // 2
        rows = (len(shown) + 1) // 2
        columns = [shown[:rows], shown[rows:]]
        with HSplit().set_content_align("lt").set_item_align("t").set_sep(_POINT_GAP).set_padding(0):
            for column in columns:
                if not column:
                    continue
                with VSplit().set_w(column_w).set_content_align("lt").set_item_align("lt").set_sep(5).set_padding(0):
                    _draw_point_header(column_w)
                    for point in column:
                        _draw_point_row(point, column_w, CHART_ACCENT)
        TextBox(
            "早 / 晚：比谱面上的时机提前或延后多少毫秒打 · 黄：黄键 · 成功率按计算设置里的微操假设估算",
            NOTE_STYLE.replace(size=14),
            use_real_line_count=True,
        ).set_w(inner)
