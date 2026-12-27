import asyncio
from collections import Counter

from src.sekai.base.image_source import AssetImageRef, MissingImageRef
from src.sekai.base.plot import ImageBox
from src.sekai.music import drawer
from src.sekai.music.model import MusicCollectionSummary, MusicListRequest
from src.sekai.profile.model import DetailedProfileCardRequest


def _walk_widgets(widget):
    yield widget
    for item in getattr(widget, "items", []):
        yield from _walk_widgets(item)


def test_music_list_has_one_summary_row_below_profile_and_only_unowned_jackets_are_gray(monkeypatch):
    async def fake_refs(_base, paths):
        return [MissingImageRef() for _ in paths]

    async def fake_profile(_profile):
        return drawer.TextBox("Profile", drawer.chrome.PILL_STYLE)

    monkeypatch.setattr(drawer, "get_asset_image_refs", fake_refs)
    monkeypatch.setattr(drawer, "get_profile_header", fake_profile)
    monkeypatch.setattr(drawer, "add_request_watermark", lambda *_: None)
    request = MusicListRequest(
        music_list=[
            {"id": 1, "difficulty": 30, "release_at": 1, "is_owned": True},
            {"id": 2, "difficulty": 30, "release_at": 2, "is_owned": False},
            {"id": 3, "difficulty": 30, "release_at": 3},
        ],
        jackets_path_list={i: f"{i}.png" for i in (1, 2, 3)},
        user_results={2: "fc"},
        required_difficulties="master",
        profile=DetailedProfileCardRequest(
            id="1", nickname="Test", region="cn", source="suite", update_time=1, leader_image_path="leader.png"
        ),
        collection=MusicCollectionSummary(owned=1, total=3, exchangeable=1, music_cards=10),
        labels={"music.collection.cards": "Music cards"},
    )
    canvas = asyncio.run(drawer._build_music_list_canvas(request))
    labels = [widget.text for widget in _walk_widgets(canvas) if isinstance(widget, drawer.TextBox)]
    assert labels[:8] == ["Profile", "已收集", "1 / 3", "可兑换", "1", "Music cards", "10", "MASTER 30"]
    # The third ImageBox is the FC badge of song 2. An old caller can omit ownership entirely.
    images = [widget for widget in _walk_widgets(canvas) if isinstance(widget, ImageBox)]
    assert [image.tint.mode if image.tint else None for image in images] == [None, "grayscale", None, None]
    _, list_panel = canvas.items[0].items
    row, level_group = list_panel.items
    assert isinstance(row, drawer.HSplit)
    width, height = row._get_self_size()
    assert width == level_group._get_self_size()[0]
    assert height <= 26


def test_music_list_preserves_counts_without_showing_a_false_zero_cost(monkeypatch):
    async def fake_refs(_base, paths):
        return [MissingImageRef() for _ in paths]

    monkeypatch.setattr(drawer, "get_asset_image_refs", fake_refs)
    request = MusicListRequest(
        music_list=[{"id": 1, "difficulty": 30, "release_at": 1, "is_owned": False}],
        jackets_path_list={1: "1.png"},
        user_results={},
        required_difficulties="master",
        collection=MusicCollectionSummary(owned=0, total=1, exchangeable=0, music_cards=0, prices_unavailable=True),
    )
    canvas = asyncio.run(drawer._build_music_list_canvas(request))
    labels = [widget.text for widget in _walk_widgets(canvas) if isinstance(widget, drawer.TextBox)]
    assert labels[:4] == ["已收集", "0 / 1", "暂时无法计算所需音乐卡", "MASTER 30"]


def test_music_list_preserves_icon_overrides_missing_refs_and_sorted_placement(monkeypatch, tmp_path):
    probed_paths = []

    async def fake_refs(base, paths):
        probed_paths.extend(paths)
        return [
            MissingImageRef() if path in {"", "jackets/5.png"} else AssetImageRef(base / path, (64, 64), "RGBA")
            for path in paths
        ]

    monkeypatch.setattr(drawer, "ASSETS_BASE_DIR", tmp_path)
    monkeypatch.setattr(drawer, "RESULT_ASSET_PATH", "results")
    monkeypatch.setattr(drawer, "get_asset_image_refs", fake_refs)
    request = MusicListRequest(
        music_list=[{"id": i, "difficulty": 30, "release_at": i} for i in [2, 1, 4, 3, 5]],
        jackets_path_list={i: f"jackets/{i}.png" for i in [2, 1, 4, 3, 5]},
        user_results={1: "ap", 2: "fc", 3: "clear", 4: "fc", 5: "", 99: "unused"},
        required_difficulties="master",
        play_result_icon_path_map={"ap": "", "fc": "icons/custom.png", "unused": "icons/not_used.png"},
    )
    canvas = asyncio.run(drawer._build_music_list_canvas(request))
    images = [item.image for item in _walk_widgets(canvas) if isinstance(item, ImageBox)]
    assert [
        image.path.relative_to(tmp_path).as_posix() if isinstance(image, AssetImageRef) else None for image in images
    ] == [
        "jackets/1.png",
        None,  # An explicit empty override remains a missing image, not the default AP icon.
        "jackets/2.png",
        "icons/custom.png",
        "jackets/3.png",
        "results/icon_clear.png",
        "jackets/4.png",
        "icons/custom.png",
        None,  # The missing jacket remains in its original sorted slot.
    ]
    counts = Counter(probed_paths)
    assert counts["icons/custom.png"] == 1
    assert counts[""] == 1
    assert "icons/not_used.png" not in counts
    assert "results/icon_ap.png" not in counts
    assert "results/icon_.png" not in counts


def test_music_list_separates_plus_levels_and_sorts_each_group(monkeypatch):
    async def fake_refs(_base, paths):
        return [MissingImageRef() for _ in paths]

    monkeypatch.setattr(drawer, "get_asset_image_refs", fake_refs)
    request = MusicListRequest(
        music_list=[
            {"id": 1, "difficulty": 30, "release_at": 1},
            {"id": 2, "difficulty": 29, "release_at": 3, "is_plus": True},
            {"id": 3, "difficulty": 29, "release_at": 4},
            {"id": 4, "difficulty": 29, "release_at": 2, "is_plus": True},
        ],
        jackets_path_list={i: f"{i}.png" for i in (1, 2, 3, 4)},
        user_results={},
        required_difficulties="master",
    )
    canvas = asyncio.run(drawer._build_music_list_canvas(request))
    labels = [item.text for item in _walk_widgets(canvas) if isinstance(item, drawer.TextBox)]
    assert labels[:8] == ["MASTER 29", "3", "MASTER 29", "+", "4", "2", "MASTER 30", "1"]
