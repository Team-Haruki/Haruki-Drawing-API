import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from PIL import Image
import pytest

from src.sekai.base.image_source import MissingImageRef
from src.sekai.base.plot import Canvas, CanvasImageBox, Frame, ImageBox, TextBox
from src.sekai.profile.drawer import CardFullThumbnailBox, CardFullThumbnailLayers
from src.sekai.profile.model import CardFullThumbnailRequest
from src.sekai.sk import drawer, rich
from src.sekai.sk.model import SK_LAYOUT_RICH, RankInfo, RankPlayerProfile, SKRequest

NOW = datetime(2026, 8, 30, 12, tzinfo=UTC)
NOW_MS = int(NOW.timestamp() * 1000)
DUMMY_IMAGE = Image.new("RGBA", (16, 16), (255, 255, 255, 255))


def _rank(rank: int, *, score: int | None = 100_000, name: str = "Player", **overrides):
    values = {
        "rank": rank,
        "name": name,
        "score": score,
        "time": NOW,
        "average_round": 10,
        "average_pt": 12_345,
        "latest_pt": 12_000,
        "speed": 50_000,
        "min20_times_3_speed": 48_000,
        "hour_round": 20,
        "record_start_at": NOW - timedelta(hours=1),
        "profile": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _profile(*, honors: int = 0, frame: bool = False, leader: str | None = "leader.png", leader_card=None):
    return SimpleNamespace(
        leader_image_path=leader,
        leader_card=leader_card,
        honors=[SimpleNamespace(name=f"honor-{index}") for index in range(honors)],
        frame_paths=SimpleNamespace(name="frame") if frame else None,
    )


def _request(**overrides):
    values = {"timezone": "UTC", "dt": NOW_MS, "region": "jp", "region_label": None, "layout": SK_LAYOUT_RICH}
    values.update(overrides)
    return SimpleNamespace(**values)


def _walk(widget):
    yield widget
    for child in getattr(widget, "items", []):
        yield from _walk(child)


def _texts(widget) -> list[str]:
    return [item.text for item in _walk(widget) if isinstance(item, TextBox)]


@pytest.fixture
def framed(monkeypatch: pytest.MonkeyPatch) -> list:
    """Stub every asset-backed part; returns the frame paths the rows were wrapped with."""
    wrapped: list = []

    async def fake_asset(*_args, **_kwargs):
        return DUMMY_IMAGE

    async def fake_honor_canvas(honor):
        if honor.name == "honor-broken":
            raise FileNotFoundError("missing honor asset")
        # as in game: the first plate is the main (wide) honor, the rest are sub honors
        return Canvas(w=380, h=80) if honor.name == "honor-0" else Canvas(w=180, h=80)

    async def fake_wrap(widget, frame_paths, *, cell):
        assert cell == "horizontal"
        wrapped.append(frame_paths)
        parent = widget.parent
        wrapper = Frame()
        if wrapper.parent is not None:
            wrapper.parent.items.remove(wrapper)
        wrapper.items = [widget]
        parent.items[parent.items.index(widget)] = wrapper
        wrapper.set_parent(parent)
        widget.set_parent(wrapper)
        return wrapper

    monkeypatch.setattr(rich, "get_asset_image_ref", fake_asset)
    monkeypatch.setattr(rich, "build_honor_badge_canvas_from_request", fake_honor_canvas)
    monkeypatch.setattr(rich, "build_full_honor_cache_key", lambda honor: f"key:{honor.name}")
    monkeypatch.setattr(rich, "wrap_with_player_frame", fake_wrap)
    monkeypatch.setattr(rich, "request_now", lambda _timezone: NOW)
    monkeypatch.setattr(rich, "add_request_watermark", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(drawer, "get_asset_image_ref", fake_asset)
    monkeypatch.setattr(drawer, "request_now", lambda _timezone: NOW)
    monkeypatch.setattr(drawer, "add_request_watermark", lambda *_args, **_kwargs: None)
    return wrapped


@pytest.mark.parametrize(
    ("layout", "expected"),
    [(None, False), ("", False), ("classic", False), ("card", False), ("rich", True), (" RICH ", True)],
)
def test_layout_key_selects_rich_only_for_its_own_value(layout, expected) -> None:
    assert rich.is_rich_layout(SimpleNamespace(layout=layout)) is expected
    assert rich.is_rich_layout(SimpleNamespace()) is False


def test_models_accept_requests_without_the_new_fields() -> None:
    rank = RankInfo(rank=1, name="player", score=1, time="2026-01-01T00:00:00Z")
    assert rank.profile is None
    request = SKRequest(id=1, region="jp", name="event", aggregate_at=2, ranks=[rank])
    assert request.layout is None
    assert RankPlayerProfile().honors == []


def test_rich_query_draws_one_row_per_rank_with_optional_profile_parts(framed) -> None:
    request = _request(
        id=42,
        name="Event",
        aggregate_at=NOW_MS + 86_400_000,
        ranks=[
            _rank(30, name="Thirty", profile=_profile(honors=5, frame=True)),
            _rank(10, name="Ten"),
            _rank(20, name="Twenty", score=None, profile=_profile(honors=1, leader=None)),
        ],
        prev_ranks=None,
        next_ranks=None,
        wl_chara_icon_path="icon.png",
    )
    canvas = asyncio.run(drawer._build_sk_canvas(request))
    texts = _texts(canvas)
    assert texts.index("Ten") < texts.index("Twenty") < texts.index("Thirty")
    assert "-" in texts  # a rank without a score
    honors = [item for item in _walk(canvas) if isinstance(item, CanvasImageBox)]
    assert len(honors) == rich.HONOR_LIMIT + 1  # five sent, three drawn; plus the single one
    assert [paths.name for paths in framed] == ["frame"]
    assert not any("还差" in text or "领先" in text for text in texts)


def _leader_card(card_id: int) -> CardFullThumbnailRequest:
    return CardFullThumbnailRequest(
        card_id=card_id,
        card_thumbnail_path=f"thumb/{card_id}.png",
        rare="rarity_4",
        frame_img_path="frame_rarity_4.png",
        attr_img_path="attr_cool.png",
        rare_img_path="rare_star_after_training.png",
        train_rank=5,
        train_rank_img_path="train_rank_5.png",
        level=60,
        is_pcard=True,
    )


def test_rich_row_draws_the_composed_leader_card_and_falls_back_to_the_bare_art(framed, monkeypatch) -> None:
    async def fake_layers(card):
        if card.card_id == 2:
            raise FileNotFoundError("missing card asset")
        base = MissingImageRef() if card.card_id == 3 else DUMMY_IMAGE  # a missing art loads as a placeholder
        return CardFullThumbnailLayers(rqd=card, base=base, rare=DUMMY_IMAGE)

    monkeypatch.setattr(rich, "get_card_full_thumbnail_layers", fake_layers)
    request = _request(
        id=42,
        name="Event",
        aggregate_at=NOW_MS + 86_400_000,
        ranks=[
            _rank(1, name="Composed", profile=_profile(leader_card=_leader_card(1))),
            _rank(2, name="Broken", profile=_profile(leader_card=_leader_card(2))),
            _rank(3, name="Bare", profile=_profile()),
            _rank(4, name="None", profile=_profile(leader=None, leader_card=_leader_card(2))),
            _rank(5, name="NoArt", profile=_profile(leader_card=_leader_card(3))),
            _rank(6, name="Placeholder", profile=_profile(leader=None, leader_card=_leader_card(3))),
        ],
        prev_ranks=None,
        next_ranks=None,
        wl_chara_icon_path=None,
    )
    canvas = asyncio.run(drawer._build_sk_canvas(request))
    canvas._get_self_size()
    thumbs = [item for item in _walk(canvas) if isinstance(item, CardFullThumbnailBox)]
    # the placeholder stays only when there is no bare art to draw instead
    assert [box.layers.rqd.card_id for box in thumbs] == [1, 3]
    assert thumbs[0]._get_self_size() == (rich.AVATAR, rich.AVATAR)
    bare = [item for item in _walk(canvas) if type(item) is ImageBox and item.image is DUMMY_IMAGE]
    assert len(bare) == 3  # the failed composition, the missing card art, and the art-only profile


@pytest.mark.parametrize("builder", ["query", "check_room"])
def test_rich_rows_widen_their_columns_for_long_scores_and_ranks(framed, builder) -> None:
    """A 1 亿+ score overflowed the fixed score column and failed the render; a 4-digit rank was clipped."""
    ranks = [
        _rank(1, name="Top", score=1_234_567_890, profile=_profile(honors=3, frame=True)),
        _rank(1_000, name="Thousand", score=123_456_789, profile=_profile(honors=1)),
        _rank(100_000, name="Far", score=99_999),
    ]
    common = {"aggregate_at": NOW_MS + 86_400_000, "wl_chara_icon_path": None}
    if builder == "query":
        request = _request(id=42, name="Event", ranks=ranks, prev_ranks=None, next_ranks=None, **common)
        canvas = asyncio.run(drawer._build_sk_canvas(request))
    else:
        request = _request(
            eid=42,
            event_name="Event",
            name=None,
            username=None,
            ranks=ranks,
            prev_rank=None,
            next_rank=None,
            update_at=NOW,
            **common,
        )
        canvas = asyncio.run(drawer._build_cf_canvas(request))
    canvas._get_self_size()  # lays out every row; an overflowing column raises here
    boxes = {item.text: item for item in _walk(canvas) if isinstance(item, TextBox)}
    for text in ("1", "1,000", "100,000", "123456.7890w", "12345.6789w"):
        assert boxes[text]._get_lines() == [text]
    columns = rich._row_columns(ranks)
    assert columns.rank_w > rich.RANK_W
    assert columns.score_w > rich.SCORE_W
    assert rich._row_columns([_rank(5, score=1_000_000)]) == rich._RowColumns()


def test_honor_plates_beyond_the_row_width_are_dropped() -> None:
    main, sub = Canvas(w=380, h=80), Canvas(w=180, h=80)
    honors = [(main, "a"), (sub, "b"), (sub, "c")]
    plate = lambda canvas: round(canvas._get_self_size()[0] * rich.HONOR_H / 80)  # noqa: E731
    full = plate(main) + 2 * plate(sub) + 2 * rich.HONOR_SEP
    assert rich._fitting_honors(honors, full) == honors
    assert rich._fitting_honors(honors, full - 1) == honors[:2]
    assert rich._fitting_honors(honors, plate(main) - 1) == []


def test_rich_query_single_rank_shows_both_neighbours(framed) -> None:
    request = _request(
        id=42,
        name="Event",
        aggregate_at=NOW_MS - 2_000,
        ranks=[_rank(20, name="Single")],
        prev_ranks=_rank(19, score=110_000),
        next_ranks=_rank(21, score=90_000),
        wl_chara_icon_path=None,
    )
    texts = _texts(asyncio.run(drawer._build_sk_canvas(request)))
    assert "活动已结束" in texts
    assert "还差 1.0000w" in texts
    assert "领先 1.0000w" in texts


def test_rich_check_room_draws_metrics_and_skips_what_the_tracker_lacks(framed) -> None:
    bare = _rank(
        31,
        name="Bare",
        average_round=None,
        average_pt=None,
        latest_pt=None,
        speed=None,
        min20_times_3_speed=None,
        hour_round=None,
        record_start_at=None,
    )
    request = _request(
        eid=42,
        event_name="Event",
        name=None,
        username=None,
        ranks=[_rank(26, name="Full", profile=_profile(honors=2, frame=True)), bare],
        prev_rank=_rank(25, score=110_000),
        next_rank=None,
        aggregate_at=NOW_MS + 86_400_000,
        update_at=NOW,
        wl_chara_icon_path=None,
    )
    texts = _texts(asyncio.run(drawer._build_cf_canvas(request)))
    assert texts.count("时速") == 1  # only the player the tracker has figures for
    assert "近 10 次平均 PT" in texts
    assert "12,345" in texts
    assert not any("还差" in text for text in texts)  # neighbours belong to the single-player view

    single = _request(
        eid=42,
        event_name="Event",
        name=None,
        username=None,
        ranks=[_rank(26, name="Full")],
        prev_rank=_rank(25, score=110_000),
        next_rank=None,
        aggregate_at=NOW_MS + 86_400_000,
        update_at=NOW,
        wl_chara_icon_path="icon.png",
    )
    single_texts = _texts(asyncio.run(drawer._build_cf_canvas(single)))
    assert "还差 1.0000w" in single_texts
    assert not any("领先" in text for text in single_texts)


def test_broken_honor_asset_drops_the_plate_not_the_row(framed) -> None:
    profile = _profile(honors=2)
    profile.honors[0].name = "honor-broken"
    request = _request(
        id=42,
        name="Event",
        aggregate_at=NOW_MS + 86_400_000,
        ranks=[_rank(1, name="Holder", profile=profile)],
        prev_ranks=None,
        next_ranks=None,
        wl_chara_icon_path=None,
    )
    canvas = asyncio.run(drawer._build_sk_canvas(request))
    assert "Holder" in _texts(canvas)
    assert len([item for item in _walk(canvas) if isinstance(item, CanvasImageBox)]) == 1


def test_rich_csb_adds_the_player_row_and_trace_totals_above_the_heat_grid(framed) -> None:
    # two samples 30 minutes apart with no score change: one parking interval
    ranks = [
        _rank(20, name="Parked", time=NOW - timedelta(minutes=40), score=100_000),
        _rank(20, name="Parked", time=NOW - timedelta(minutes=35), score=101_000),
        _rank(20, name="Parked", time=NOW - timedelta(minutes=5), score=101_000),
        _rank(20, name="Parked", time=NOW, score=102_000),
    ]
    request = _request(
        eid=42,
        event_name="Event",
        ranks=ranks,
        aggregate_at=NOW_MS + 86_400_000,
        update_at=NOW,
        wl_chara_icon_path=None,
        profile=_profile(honors=2, frame=True),
    )
    canvas, _ = asyncio.run(drawer._build_csb_canvas(request))
    texts = _texts(canvas)
    assert texts.index("Parked") < texts.index("T20“Parked”各小时 PT 变化次数")
    kpi = {label: texts[texts.index(label) + 1] for label in ("累计周回数", "停车次数", "停车总时长")}
    assert kpi["累计周回数"] == "2"  # two score changes
    assert kpi["停车次数"] == "1"  # the half hour without one
    assert kpi["停车总时长"] != "-"
    assert [paths.name for paths in framed] == ["frame"]

    classic = _request(**{**vars(request), "layout": None})
    assert "累计周回数" not in _texts(asyncio.run(drawer._build_csb_canvas(classic))[0])


def test_rich_csb_without_a_profile_still_draws_the_row(framed) -> None:
    request = _request(
        eid=42,
        event_name="Event",
        ranks=[_rank(20, name="Plain", time=NOW - timedelta(minutes=1)), _rank(20, name="Plain")],
        aggregate_at=NOW_MS + 86_400_000,
        update_at=NOW,
        wl_chara_icon_path=None,
        profile=None,
    )
    texts = _texts(asyncio.run(drawer._build_csb_canvas(request))[0])
    assert "Plain" in texts
    assert texts[texts.index("停车总时长") + 1] == "-"  # no parking
    assert framed == []


def test_rich_player_trace_draws_one_row_per_charted_player(framed) -> None:
    primary = [
        _rank(30, name="Primary", time=NOW - timedelta(hours=2), score=100_000),
        _rank(20, name="Primary", time=NOW - timedelta(minutes=1), score=200_000),
        _rank(101, name="Primary", time=NOW, score=210_000),  # off the chart's top-100 axis
    ]
    request = _request(
        event_id=42,
        wl_chara_icon_path=None,
        ranks=primary,
        ranks2=[_rank(150, name="OffChart")],
        compare_rank=None,
        compare_rank_trace=None,
        compare_rank_latest=None,
        compare_rank_line_score=None,
        profile=_profile(honors=1, frame=True),
        profile2=_profile(honors=1),
    )
    canvas = asyncio.run(drawer._build_player_trace_canvas(request))
    texts = _texts(canvas)
    assert "20" in texts  # the row shows the point the line ends on
    assert "101" not in texts
    assert "OffChart" not in texts  # a player the chart leaves out gets no row
    assert [paths.name for paths in framed] == ["frame"]

    two = _request(**{**vars(request), "ranks2": [_rank(25, name="Second")]})
    rows = asyncio.run(rich.load_player_trace_rows(two))
    assert [(latest.name, accent) for latest, _, accent in rows] == [
        ("Primary", rich.TRACE_PRIMARY_ACCENT),
        ("Second", rich.TRACE_SECONDARY_ACCENT),
    ]
