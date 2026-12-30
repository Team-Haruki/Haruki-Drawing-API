"""谱面精算 and 微操 on the deck page: off by default, labelled by what each deck was really scored with."""

from __future__ import annotations

import io

from PIL import Image
from pydantic import ValidationError
import pytest

from src.sekai.base import chrome
from src.sekai.deck import chart_score, drawer
from src.sekai.deck.model import (
    CHART_MICRO_POINTS_MAX,
    DeckCardData,
    DeckChartMicroPoint,
    DeckChartMicroTiming,
    DeckChartScore,
    DeckChartScoring,
    DeckData,
    DeckRequest,
)
from src.sekai.profile.model import CardFullThumbnailRequest, DetailedProfileCardRequest

MICRO = {"fps": 120, "hit_sigma_ms": 13, "hit_bias_ms": 0, "success_rate": None}
CHART_WORDS = ("谱面", "微操", "房主", "Live 分数", "最差 ", "最差顺序 ", "任意顺序")


def _card() -> DeckCardData:
    return DeckCardData(
        card_thumbnail=CardFullThumbnailRequest(
            card_id=101,
            card_thumbnail_path="card.png",
            rare="rarity_4",
            frame_img_path="frame.png",
            attr_img_path="attr.png",
            rare_img_path="rare.png",
            train_rank=2,
            is_after_training=True,
        ),
        chara_id=1,
        skill_level="4",
        skill_rate=125.5,
        event_bonus_rate=0.0,
    )


def _chart(score: int = 1_000_000, *, micro: bool = False, low: int = 30_000, high: int = 0) -> dict:
    return {
        "score": score,
        "score_min": score - low,
        "score_max": score + high,
        "micro_score": score + 4_000 if micro else None,
        "micro_score_max": score + 6_000 if micro else None,
    }


def _deck(score: int = 1_000_000, **overrides) -> DeckData:
    values = {
        "card_data": [_card()] * 5,
        "score": score,
        "live_score": score,
        "total_power": 300_000,
        "challenge_score_delta": 10,
        "event_bonus_rate": 200.0,
        "multi_live_score_up": 150.0,
    }
    values.update(overrides)
    return DeckData(**values)


def _request(decks: list[DeckData] | None = None, **overrides) -> DeckRequest:
    values = {
        "region": "jp",
        "profile": DetailedProfileCardRequest(
            id="1", region="jp", nickname="P", source="suite", update_time=1, leader_image_path="leader.png"
        ),
        "deck_data": decks if decks is not None else [_deck(1_000_000), _deck(990_000), _deck(980_000)],
        "recommend_type": "challenge",
        "live_type": "solo",
        "music_title": "Song",
        "music_id": 10,
        "music_diff": "master",
        "skill_order_choose_strategy": "max",
        "model_name": ["dfs", "ga", "dfs"],
        "is_max_deck": True,
        "dt": 1_797_567_349_332,
    }
    values.update(overrides)
    return DeckRequest(**values)


def _scoring(**overrides) -> dict:
    values = {"exact": True, "room_owner": False, "micro": None, "micro_points": [], "notice": None}
    values.update(overrides)
    return values


def _point(index: int, **overrides) -> dict:
    values = {
        "time": 10.0 + index * 7.25,
        "note_type": "normal",
        "critical": False,
        "skill_index": min(5, index // 3),
        "aim_ms": 12.4 if index % 2 else -15.6,
        "earliest_ms": 0.0,
        "latest_ms": 30.0,
        "success_rate": 0.9,
        "skill_score": 0.001 * (index + 1),
    }
    values.update(overrides)
    return values


def _assets() -> drawer._DeckRecommendAssets:
    return drawer._DeckRecommendAssets(
        chara_icon=None,
        wl_chara_icon=None,
        unit_logo=None,
        attr_icon=None,
        music_cover=Image.new("RGBA", (96, 96), "orange"),
        canvas_thumbnail=None,
        card_layers={(101, True, "card.png"): object()},
        compare_music_imgs={"cover.png": Image.new("RGBA", (96, 96), "pink")},
        planner_music_imgs={},
    )


@pytest.fixture
def page(monkeypatch):
    """Build the deck page with stub assets; returns (canvas, every text drawn, every text box)."""
    monkeypatch.setenv("HARUKI_BG_TEST_HOUR", "12.0")

    async def load_assets(_request):
        return _assets()

    monkeypatch.setattr(drawer, "_load_deck_recommend_assets", load_assets)
    monkeypatch.setattr(
        drawer, "CardFullThumbnailBox", lambda _layers, *, size: drawer.Spacer(w=size[0] or size[1], h=size[1])
    )

    async def build(request: DeckRequest):
        boxes = []
        original = drawer.TextBox

        def text_box(text, *args, **kwargs):
            box = original(text, *args, **kwargs)
            boxes.append(box)
            return box

        with pytest.MonkeyPatch.context() as patch:
            for module in (drawer, chrome, chart_score):
                patch.setattr(module, "TextBox", text_box)
            canvas = await drawer._build_deck_recommend_canvas(request)
        return canvas, [box.text for box in boxes], boxes

    return build


def _chart_texts(texts: list[str]) -> list[str]:
    return [text for text in texts if any(word in text for word in CHART_WORDS)]


def _same_pixels(a: Image.Image, b: Image.Image) -> bool:
    # Not ImageChops' getbbox(): for RGBA it looks at the alpha channel only.
    return a.size == b.size and a.convert("RGBA").tobytes() == b.convert("RGBA").tobytes()


def test_same_pixels_sees_a_colour_change():
    red, blue = (Image.new("RGBA", (1, 1), colour) for colour in ("red", "blue"))
    assert _same_pixels(red, red.copy())
    assert not _same_pixels(red, blue)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


def test_chart_fields_are_absent_by_default():
    request = _request()
    assert request.chart_scoring is None
    assert all(deck.chart_score is None for deck in request.deck_data)
    dumped = DeckRequest(**request.model_dump(mode="json"))
    assert dumped.chart_scoring is None


def test_chart_scoring_accepts_the_contract_and_round_trips():
    request = _request(
        [_deck(chart_score=_chart(micro=True)), _deck(990_000)],
        chart_scoring=_scoring(room_owner=True, micro=MICRO, micro_points=[_point(0), _point(1)], notice="提示"),
    )
    again = DeckRequest(**request.model_dump(mode="json"))
    assert again.chart_scoring == request.chart_scoring
    assert again.deck_data[0].chart_score.micro_score == 1_004_000
    assert again.deck_data[1].chart_score is None
    assert again.chart_scoring.micro_points[1].skill_index == 0


def test_micro_points_tell_none_from_empty():
    assert DeckChartScoring(exact=True).micro_points is None
    assert DeckChartScoring(exact=True, micro_points=[]).micro_points == []
    assert DeckChartScoring(exact=True, micro_points=None).micro_points is None


@pytest.mark.parametrize(
    "micro",
    [
        {**MICRO, "fps": float("nan")},
        {**MICRO, "fps": float("inf")},
        {**MICRO, "fps": 0},
        {**MICRO, "hit_sigma_ms": -1},
        {**MICRO, "hit_sigma_ms": float("inf")},
        {**MICRO, "hit_bias_ms": float("nan")},
        {**MICRO, "success_rate": 1.5},
        {**MICRO, "success_rate": float("nan")},
    ],
)
def test_micro_timing_rejects_values_that_are_not_finite_or_out_of_range(micro):
    with pytest.raises(ValidationError):
        DeckChartMicroTiming(**micro)


@pytest.mark.parametrize(
    "overrides",
    [
        {"time": float("nan")},
        {"time": -1},
        {"skill_index": 6},
        {"skill_index": -1},
        {"aim_ms": float("inf")},
        {"earliest_ms": float("nan")},
        {"latest_ms": float("-inf")},
        {"success_rate": 1.01},
        {"success_rate": float("nan")},
        {"skill_score": float("inf")},
        {"skill_score": -0.1},
        {"note_type": "x" * 65},
    ],
)
def test_micro_point_rejects_values_that_are_not_finite_or_out_of_range(overrides):
    with pytest.raises(ValidationError):
        DeckChartMicroPoint(**_point(0, **overrides))


def test_micro_point_list_and_notice_are_bounded():
    points = [_point(0)] * CHART_MICRO_POINTS_MAX
    assert len(DeckChartScoring(exact=True, micro_points=points).micro_points) == CHART_MICRO_POINTS_MAX
    with pytest.raises(ValidationError):
        DeckChartScoring(exact=True, micro_points=[*points, _point(0)])
    with pytest.raises(ValidationError):
        DeckChartScoring(exact=True, notice="长" * 513)


@pytest.mark.parametrize("field", ["score", "score_min", "score_max", "micro_score", "micro_score_max"])
@pytest.mark.parametrize("value", [-1, 2**32 + 1])
def test_chart_score_rejects_impossible_scores(field, value):
    with pytest.raises(ValidationError):
        DeckChartScore(**{**_chart(micro=True), field: value})


# ---------------------------------------------------------------------------
# Off by default
# ---------------------------------------------------------------------------


def test_every_chart_hook_is_silent_without_chart_scoring():
    request = _request()
    deck = request.deck_data[0]
    assert chart_score.chart_coverage(request) == "none"
    assert chart_score.chart_mode(request, deck) is None
    assert chart_score.results_header_chips(request) == ([], [])
    assert chart_score.micro_setting_texts(request) == []
    assert chart_score.chart_note_texts(request) == []
    with drawer.Canvas() as canvas:
        chart_score.draw_deck_chart_tag(request, deck, size=11)
        chart_score.draw_hero_chart_strip(request, deck, 800, (0, 0, 0, 255), pt_page=False)
        chart_score.draw_row_chart_range(request, deck, 200, pt_page=False)
        chart_score.draw_micro_points_panel(request, 900, 14)
    assert canvas.items == []


def test_calc_chip_rows_keep_the_strategy_row_as_it_was():
    style = drawer.TextStyle(font=drawer.DEFAULT_FONT, size=14)
    assert drawer._calc_chip_rows([], [], style, 800) == []
    assert drawer._calc_chip_rows(["a", "b"], [], style, 800) == [["a", "b"]]
    assert drawer._calc_chip_rows(["a"], ["m", "n"], style, 800) == [["a", "m", "n"]]
    assert drawer._calc_chip_rows([], ["m"], style, 800) == [["m"]]
    assert drawer._calc_chip_rows(["a" * 40], ["m" * 40, "n"], style, 100) == [["a" * 40], ["m" * 40], ["n"]]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({}, id="challenge"),
        pytest.param({"recommend_type": "event", "live_type": "multi", "event_id": 9, "target": "score"}, id="event"),
        pytest.param({"recommend_type": "no_event", "live_type": "auto", "auto_score_notice": "AUTO"}, id="no-event"),
        pytest.param({"music_compare": True}, id="compare"),
    ],
)
async def test_page_without_chart_fields_is_pixel_identical_to_an_inert_chart_request(page, overrides):
    """A request that never asked for chart scoring, one that sends the fields as null, and one whose
    ``chart_scoring`` carries nothing to draw all give the same pixels and the same texts."""
    plain = _request(**overrides)
    explicit_null = DeckRequest(**{**plain.model_dump(mode="json"), "chart_scoring": None})
    inert = _request(chart_scoring=_scoring(exact=False), **overrides)

    canvas, texts, _ = await page(plain)
    reference = await canvas.get_img()
    assert _chart_texts(texts) == []
    for other in (explicit_null, inert):
        other_canvas, other_texts, _ = await page(other)
        assert other_texts == texts
        assert _same_pixels(reference, await other_canvas.get_img())


@pytest.mark.anyio
async def test_page_without_chart_fields_is_pixel_identical_on_skia(page):
    pytest.importorskip("haruki_skia_renderer")
    from src.sekai.skia_renderer.canvas import render_canvas_payload

    images = []
    for request in (_request(), _request(chart_scoring=_scoring(exact=False))):
        canvas, _, _ = await page(request)
        payload = await render_canvas_payload(canvas, endpoint="deck_recommend")
        assert payload is not None
        images.append(Image.open(io.BytesIO(payload.image_bytes)))
    assert _same_pixels(*images)


# ---------------------------------------------------------------------------
# Exact or estimate, and which decks
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("exact", "label", "other"),
    [(True, "谱面精算", "按谱面估算"), (False, "按谱面估算", "谱面精算")],
)
async def test_label_says_exact_only_when_the_request_does(page, exact, label, other):
    decks = [_deck(chart_score=_chart()), _deck(990_000, chart_score=_chart(990_000))]
    _, texts, _ = await page(_request(decks, chart_scoring=_scoring(exact=exact)))

    assert texts.count(label) == 1  # once, on the section header: every deck shares it
    assert other not in texts
    assert "未用谱面" not in texts
    assert sum(text.startswith(f"{label}：") for text in texts) == 1


def test_exact_is_a_solid_chip_and_an_estimate_a_soft_one():
    decks = [_deck(chart_score=_chart())]
    exact = chart_score.results_header_chips(_request(decks, chart_scoring=_scoring(exact=True)))
    estimate = chart_score.results_header_chips(_request(decks, chart_scoring=_scoring(exact=False)))
    assert exact == ([("谱面精算", chart_score.CHART_ACCENT)], [])
    assert estimate == ([], [("按谱面估算", chart_score.CHART_ACCENT)])


@pytest.mark.anyio
async def test_deck_without_chart_score_is_never_labelled(page):
    """``chart_scoring`` present but no deck scored from the chart: only the notice is drawn."""
    notice = "这首歌没有可用的谱面，本次按常规方式估算"
    _, texts, _ = await page(_request(chart_scoring=_scoring(notice=notice, micro=MICRO, micro_points=None)))

    assert notice in texts
    assert "谱面精算" not in texts
    assert "按谱面估算" not in texts
    assert "未用谱面" not in texts
    assert not any(text.startswith(("谱面精算：", "微操：在")) for text in texts)


@pytest.mark.anyio
async def test_comparison_labels_each_song_by_its_own_source(page):
    decks = [
        _deck(1_000_000, chart_score=_chart(), music_title="A", music_id=1, music_cover_path="cover.png"),
        _deck(990_000, music_title="B", music_id=2, music_cover_path="cover.png"),
        _deck(980_000, chart_score=_chart(980_000), music_title="C", music_id=3, music_cover_path="cover.png"),
        _deck(970_000, music_title="D", music_id=4, music_cover_path="cover.png"),
    ]
    request = _request(decks, music_compare=True, chart_scoring=_scoring(micro_points=None), model_name=["dfs"] * 4)
    _, texts, _ = await page(request)

    assert chart_score.chart_coverage(request) == "some"
    assert chart_score.results_header_chips(request) == ([], [])
    assert texts.count("谱面精算") == 2
    assert texts.count("未用谱面") == 2
    assert [chart_score.chart_mode(request, deck) for deck in decks] == ["exact", None, "exact", None]
    assert any("未用谱面" in text and "原来的方式" in text for text in texts)


@pytest.mark.anyio
async def test_comparison_of_estimates_never_says_exact(page):
    decks = [_deck(chart_score=_chart()), _deck(990_000)]
    _, texts, _ = await page(_request(decks, music_compare=True, chart_scoring=_scoring(exact=False)))

    assert texts.count("按谱面估算") == 1
    assert texts.count("未用谱面") == 1
    assert "谱面精算" not in texts


# ---------------------------------------------------------------------------
# Scores: skill order range and micro-timing
# ---------------------------------------------------------------------------


def _strip_cells(request: DeckRequest) -> list[tuple[str, int, bool]]:
    groups = chart_score._hero_cells(request, request.deck_data[0].chart_score)
    return [cell for group in groups for cell in group]


def test_challenge_strip_runs_from_worst_to_best_order():
    request = _request([_deck(chart_score=_chart())], chart_scoring=_scoring())
    assert _strip_cells(request) == [("最差顺序", 970_000, False), ("最优顺序", 1_000_000, True)]


@pytest.mark.parametrize(
    ("strategy", "label"), [("average", "平均顺序"), ("specific", "指定顺序"), (None, "当前顺序"), ("max", "当前顺序")]
)
def test_strip_names_the_requested_order_between_the_bounds(strategy, label):
    request = _request(
        [_deck(chart_score=_chart(high=20_000))], chart_scoring=_scoring(), skill_order_choose_strategy=strategy
    )
    assert _strip_cells(request) == [
        ("最差顺序", 970_000, False),
        (label, 1_000_000, True),
        ("最优顺序", 1_020_000, False),
    ]


def test_strip_collapses_when_the_order_does_not_matter():
    request = _request([_deck(chart_score=_chart(low=0))], chart_scoring=_scoring())
    assert _strip_cells(request) == [("任意顺序", 1_000_000, True)]


def test_micro_scores_are_shown_as_sent_and_never_added_up():
    """The deck's own score already holds the expected gain; the strip only repeats the fields it was given."""
    request = _request(
        [_deck(1_004_000, chart_score=_chart(micro=True))], chart_scoring=_scoring(micro=MICRO, micro_points=[])
    )
    assert _strip_cells(request) == [
        ("最差顺序", 970_000, False),
        ("最优顺序", 1_000_000, False),
        ("微操期望", 1_004_000, True),
        ("微操全部成功", 1_006_000, False),
    ]
    assert drawer._metric_value(request, request.deck_data[0], "score") == "1,004,000"


def test_micro_cells_need_micro_timing_to_be_on():
    request = _request([_deck(chart_score=_chart(micro=True))], chart_scoring=_scoring(micro=None))
    assert [label for label, _, _ in _strip_cells(request)] == ["最差顺序", "最优顺序"]


@pytest.mark.anyio
async def test_pt_page_titles_the_strip_as_live_score_and_keeps_rows_clean(page):
    decks = [_deck(561, live_score=2_612_000, chart_score=_chart(2_612_000)), _deck(557, chart_score=_chart())]
    request = _request(
        decks,
        recommend_type="event",
        event_id=9,
        live_type="multi",
        target="score",
        chart_scoring=_scoring(exact=False),
    )
    _, texts, _ = await page(request)

    assert "Live 分数" in texts
    assert "2,612,000" in texts  # the live score, in the strip
    assert drawer._metric_value(request, decks[0], "score") == "561"  # the main number stays PT
    assert not any(text.startswith(("最差 ", "不微操 ")) for text in texts)


@pytest.mark.anyio
async def test_score_page_rows_carry_the_order_range_when_it_fits(page):
    decks = [_deck(chart_score=_chart()), _deck(990_000, chart_score=_chart(990_000))]
    _, texts, _ = await page(_request(decks, chart_scoring=_scoring()))
    assert "最差顺序 960,000" in texts  # the row's own number is already the best order
    assert "Live 分数" not in texts

    average = [_deck(chart_score=_chart(high=20_000)), _deck(990_000, chart_score=_chart(990_000, high=20_000))]
    _, texts, _ = await page(_request(average, chart_scoring=_scoring(), skill_order_choose_strategy="average"))
    assert "最差 960,000 · 最优 1,010,000" in texts

    micro_decks = [_deck(chart_score=_chart(micro=True)), _deck(994_000, chart_score=_chart(990_000, micro=True))]
    _, texts, _ = await page(_request(micro_decks, chart_scoring=_scoring(micro=MICRO)))
    assert "不微操 960,000 ~ 990,000" in texts


@pytest.mark.anyio
async def test_long_numbers_do_not_widen_the_page_or_lose_digits(page, real_fonts):
    huge = {
        "score": 2_135_137_322,
        "score_min": 2_024_026_211,
        "score_max": 2_135_137_322,
        "micro_score": 2_147_483_000,
        "micro_score_max": 2_147_483_647,
    }
    decks = [_deck(2_147_483_000, chart_score=huge), _deck(2_147_000_000, chart_score=huge)]
    plain_canvas, _, _ = await page(_request([_deck(2_147_483_000), _deck(2_147_000_000)]))
    canvas, texts, boxes = await page(
        _request(decks, chart_scoring=_scoring(micro=MICRO, micro_points=[_point(i) for i in range(12)]))
    )

    assert (await canvas.get_img()).width == (await plain_canvas.get_img()).width
    for value in ("2,024,026,211", "2,135,137,322", "2,147,483,000", "2,147,483,647"):
        assert value in texts
    numbers = [box for box in boxes if box.text.replace(",", "").isdigit() and len(box.text) >= 13]
    assert len(numbers) >= 5
    for box in numbers:
        assert box._get_lines() == [box.text]


# ---------------------------------------------------------------------------
# Micro-timing assumption and points
# ---------------------------------------------------------------------------


def test_micro_setting_chips_state_the_assumption():
    def texts(**scoring):
        return chart_score.micro_setting_texts(_request(chart_scoring=_scoring(**scoring)))

    assert texts() == []
    assert texts(micro=MICRO) == ["微操：120 帧 · 打击误差 ±13 ms"]
    assert texts(micro=MICRO, room_owner=True) == ["微操：120 帧 · 打击误差 ±13 ms", "按房主计算"]
    assert texts(micro={**MICRO, "fps": 59.94, "hit_sigma_ms": 21.5, "hit_bias_ms": -4.5}) == [
        "微操：59.94 帧 · 打击误差 ±21.5 ms · 习惯偏早 4.5 ms"
    ]
    assert texts(micro={**MICRO, "hit_bias_ms": 3}) == ["微操：120 帧 · 打击误差 ±13 ms · 习惯偏晚 3 ms"]
    # A fixed success rate replaces the other three.
    assert texts(micro={**MICRO, "success_rate": 0.8}) == ["微操：每处成功率 80%"]


def test_micro_point_cells_are_readable():
    assert chart_score.format_song_time(83.44) == "1:23.4"
    assert chart_score.format_song_time(59.96) == "1:00.0"
    assert chart_score.format_song_time(5.04) == "0:05.0"
    assert chart_score.format_song_time(0) == "0:00.0"
    assert [chart_score.skill_label(index) for index in range(6)] == [
        "技能 1",
        "技能 2",
        "技能 3",
        "技能 4",
        "技能 5",
        "队长",
    ]
    assert chart_score.format_aim(-14.6)[0] == "早 15 ms"
    assert chart_score.format_aim(9.2)[0] == "晚 9 ms"
    assert chart_score.format_aim(0.2)[0] == "准点"
    assert chart_score.format_rate(0.874)[0] == "87%"
    assert chart_score.format_rate(1.0)[0] == "100%"


def test_every_engine_note_type_has_a_chinese_name_and_unknown_ones_are_shown_as_they_are():
    engine_types = (
        "normal",
        "flick",
        "long",
        "long_end",
        "long_end_flick",
        "friction",
        "friction_flick",
        "friction_long",
        "friction_long_end",
    )
    names = [chart_score.note_type_name(note_type) for note_type in engine_types]
    assert len(set(names)) == len(engine_types)
    assert not any(name.isascii() for name in names)
    assert chart_score.note_type_name("something_new") == "something_new"
    assert chart_score.note_type_name("") == "音符"


def test_micro_points_are_capped_to_the_most_valuable_and_shown_in_song_order():
    points = [DeckChartMicroPoint(**_point(index, time=200.0 - index)) for index in range(25)]
    shown, hidden = chart_score.select_micro_points(points)

    assert len(shown) == chart_score.MICRO_POINT_CAP == 10
    assert hidden == 15
    assert {point.skill_score for point in shown} == {point.skill_score for point in points[-10:]}
    assert [point.time for point in shown] == sorted(point.time for point in shown)

    few, none_hidden = chart_score.select_micro_points(points[:4])
    assert len(few) == 4
    assert none_hidden == 0


@pytest.mark.anyio
async def test_micro_panel_lists_the_points_and_says_how_many_are_left_out(page):
    points = [_point(index) for index in range(25)]
    points[24].update(note_type="friction_flick", critical=True, skill_index=5, aim_ms=18.6, success_rate=0.42)
    decks = [_deck(1_004_000, chart_score=_chart(micro=True))]
    request = _request(decks, chart_scoring=_scoring(micro=MICRO, micro_points=points, room_owner=True))
    _, texts, _ = await page(request)

    assert "微操点" in texts
    assert "25 处" in texts
    assert "只列出收益最高的 10 处，还有 15 处没有列出" in texts
    times = [text for text in texts if text[:1].isdigit() and ":" in text and "." in text]
    assert len(times) == 10
    assert times == sorted(times, key=lambda text: float(text.split(":")[0]) * 60 + float(text.split(":")[1]))
    for expected in ("擦键滑键", "黄", "队长", "晚 19 ms", "42%", "微操：120 帧 · 打击误差 ±13 ms", "按房主计算"):
        assert expected in texts
    assert any("房主" in text and "你" in text for text in texts)
    # skill_score ranks the points but is a coefficient, never drawn as a number
    assert not any("0.025" in text for text in texts)


@pytest.mark.anyio
async def test_micro_on_without_points_says_so_in_one_sentence(page):
    decks = [_deck(chart_score=_chart(micro=True))]
    _, texts, _ = await page(_request(decks, chart_scoring=_scoring(micro=MICRO, micro_points=[])))

    assert "微操点" in texts
    assert sum("没有可微操的点" in text for text in texts) == 1
    assert "歌曲时间" not in texts


@pytest.mark.anyio
async def test_micro_points_of_none_draw_neither_list_nor_sentence(page):
    """A music comparison: every song has its own points, so they are not part of the picture."""
    decks = [_deck(chart_score=_chart(micro=True)), _deck(990_000)]
    request = _request(decks, music_compare=True, chart_scoring=_scoring(micro=MICRO, micro_points=None))
    _, texts, _ = await page(request)

    assert "微操点" not in texts
    assert not any("没有可微操的点" in text for text in texts)
    assert "微操：120 帧 · 打击误差 ±13 ms" in texts  # the assumption is still stated
    assert "微操期望" in texts


@pytest.mark.anyio
async def test_micro_points_are_ignored_when_micro_timing_is_off(page):
    decks = [_deck(chart_score=_chart())]
    _, texts, _ = await page(_request(decks, chart_scoring=_scoring(micro=None, micro_points=[_point(0)])))
    assert "微操点" not in texts
    assert not any("微操" in text for text in texts)


@pytest.mark.anyio
@pytest.mark.parametrize("width", [860, 1064])
async def test_micro_panel_keeps_to_the_panel_width(width):
    points = [_point(index, note_type="friction_long_end", critical=True) for index in range(10)]
    request = _request(chart_scoring=_scoring(micro=MICRO, micro_points=points))
    with drawer.Canvas(bg=None) as canvas:
        chart_score.draw_micro_points_panel(request, width, drawer._PANEL_PAD)
    assert (await canvas.get_img()).width == width
