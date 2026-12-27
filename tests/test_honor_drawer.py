from pathlib import Path

from PIL import Image, ImageDraw
import pytest

from src.core.pillow_telemetry import (
    begin_pillow_touch_scope,
    end_pillow_touch_scope,
    take_pillow_touch_snapshot,
)
from src.sekai.base.utils import AssetImageRef
from src.sekai.honor.drawer import compose_full_honor_image_from_loaded_assets
from src.sekai.honor.model import HonorRequest
from src.sekai.honor.widget import (
    build_honor_badge_canvas,
    event_rank_position,
    honor_level_icon_slots,
    live_master_lit_star_count,
)
from src.sekai.skia_renderer.canvas import build_canvas_ir


@pytest.mark.parametrize(
    ("group_type", "rank_path", "expected_pos"),
    [
        # UIPartsRankLiveHonorImage: the tier image is stretched into (11, 40)-(169, 80).
        ("rank_match", "rank.png", (11, 40)),
        # HonorUtility.UpdateRankView: native size, centred on the slot.
        ("wl_event", "/assets/honor_top_100_event/rank.png", (85, 35)),
        ("event", "rank.png", (85, 35)),
    ],
)
def test_normal_honor_selects_rank_overlay_position(
    group_type: str, rank_path: str, expected_pos: tuple[int, int]
) -> None:
    rank = Image.new("RGBA", (10, 10), (255, 0, 0, 255))
    image = compose_full_honor_image_from_loaded_assets(
        HonorRequest(
            honor_type="normal",
            group_type=group_type,
            rank_img_path=rank_path,
            is_main_honor=False,
        ),
        {
            "honor_img": Image.new("RGBA", (180, 80), (0, 0, 0, 0)),
            "rank_img": rank,
        },
    )

    assert image is not None
    assert image.getpixel(expected_pos) == (255, 0, 0, 255)


def test_event_rank_position_follows_update_rank_view() -> None:
    assert event_rank_position((150, 78), True) == (190, 1)
    assert event_rank_position((380, 80), True) == (0, 0)
    assert event_rank_position((120, 38), False) == (30, 42)
    assert event_rank_position((180, 80), False) == (0, 0)


def test_level_icons_use_five_slots_and_upgrade_in_place() -> None:
    assert honor_level_icon_slots(0) == []
    assert honor_level_icon_slots(3) == [(0, False), (1, False), (2, False)]
    assert honor_level_icon_slots(7) == [(0, True), (1, True), (2, False), (3, False), (4, False)]
    assert honor_level_icon_slots(10) == [(i, True) for i in range(5)]
    assert honor_level_icon_slots(11) == [(0, False)]
    assert honor_level_icon_slots(21) == [(0, False)]


def test_character_honor_level_icons_sit_at_game_rect() -> None:
    lv = Image.new("RGBA", (16, 16), (255, 0, 0, 255))
    lv6 = Image.new("RGBA", (16, 16), (0, 0, 255, 255))
    image = compose_full_honor_image_from_loaded_assets(
        HonorRequest(honor_type="normal", group_type="character", honor_level=6, is_main_honor=True),
        {"honor_img": Image.new("RGBA", (380, 80), (0, 0, 0, 255)), "lv_img": lv, "lv6_img": lv6},
    )
    assert image is not None
    assert image.getpixel((51, 64)) == (0, 0, 255, 255)  # slot 0 upgraded
    assert image.getpixel((50, 64)) == (0, 0, 0, 255)
    assert image.getpixel((67, 64)) == (255, 0, 0, 255)  # slot 1 plain
    assert image.getpixel((51, 63)) == (0, 0, 0, 255)


def test_live_master_star_count() -> None:
    assert live_master_lit_star_count(1) == 1
    assert live_master_lit_star_count(9) == 9
    assert live_master_lit_star_count(10) == 10
    assert live_master_lit_star_count(23) == 3


def _live_master(main: bool, level: int = 3, count: str | None = "137") -> HonorRequest:
    return HonorRequest(
        honor_type="normal",
        group_type="fc_ap",
        honor_rarity="highest",
        honor_level=level,
        fc_or_ap_level=count,
        is_main_honor=main,
    )


def test_live_master_scroll_is_stretched_to_its_rect() -> None:
    scroll = Image.new("RGBA", (90, 24), (255, 0, 0, 255))
    for main, (x, y) in ((True, (218, 2)), (False, (40, 2))):
        size = (380, 80) if main else (180, 80)
        image = compose_full_honor_image_from_loaded_assets(
            _live_master(main, count=None),
            {"honor_img": Image.new("RGBA", size, (0, 0, 0, 255)), "scroll_img": scroll},
        )
        assert image is not None
        assert image.getpixel((x, y)) == (255, 0, 0, 255)
        assert image.getpixel((x + 100, y + 74)) == (255, 0, 0, 255)
        assert image.getpixel((x - 1, y)) == (0, 0, 0, 255)
        assert image.getpixel((x + 101, y + 75)) == (0, 0, 0, 255)


def test_live_master_draws_stars_on_main_only_and_digits_on_both() -> None:
    main = compose_full_honor_image_from_loaded_assets(
        _live_master(True), {"honor_img": Image.new("RGBA", (380, 80), (0, 0, 0, 255))}
    )
    sub = compose_full_honor_image_from_loaded_assets(
        _live_master(False), {"honor_img": Image.new("RGBA", (180, 80), (0, 0, 0, 255))}
    )
    assert main is not None
    assert sub is not None
    # Star 1 centre (231.93, 69.17) is lit (yellow), star 4 centre (224.09, 28.7) unlit (grey).
    r, g, b, _ = main.getpixel((232, 69))
    assert r > 200
    assert g > 200
    assert b < 120
    r, g, b, _ = main.getpixel((224, 29))
    assert abs(r - b) < 40
    assert r > 100
    # Digits: white, upper edge at y 52, centred on x 268.7 (main) / 90.5 (sub).
    for image, centre in ((main, 268), (sub, 90)):
        rows = [y for y in range(80) if any(image.getpixel((x, y))[0] > 200 for x in range(centre - 4, centre + 4))]
        assert rows
        assert 52 <= min(rows) <= 57
        assert max(rows) <= 72
    assert sub.getpixel((60, 69))[:3] == (0, 0, 0)  # no stars on the sub slot


def test_event_honor_has_no_scroll_or_level_text(tmp_path) -> None:
    base_path = tmp_path / "base.png"
    scroll_path = tmp_path / "scroll.png"
    Image.new("RGBA", (180, 80), (0, 0, 0, 0)).save(base_path)
    Image.new("RGBA", (90, 24), (255, 0, 0, 255)).save(scroll_path)
    request = HonorRequest(
        honor_type="normal",
        group_type="event",
        honor_rarity="middle",
        honor_level=3,
        fc_or_ap_level="3",
        is_main_honor=False,
    )
    canvas = build_honor_badge_canvas(
        request,
        {"honor_img": _asset_ref(base_path), "scroll_img": _asset_ref(scroll_path)},
    )
    assert canvas is not None
    token = begin_pillow_touch_scope()
    try:
        builder, mem_images = build_canvas_ir(canvas, assets_base_dir=str(tmp_path), export_format="png")
        touches = take_pillow_touch_snapshot()
    finally:
        end_pillow_touch_scope(token)
    nodes = list(_walk_ir(builder.build()["root"]))
    assert touches.counts == {}
    assert mem_images == {}
    assert not [node for node in nodes if node.get("type") == "Text"]
    assert not [node for node in nodes if node.get("type") == "Image" and "scroll" in str(node.get("path"))]


def _bonds_request(*, main: bool = False) -> HonorRequest:
    return HonorRequest(
        honor_type="bonds",
        honor_rarity="middle",
        honor_level=0,
        is_main_honor=main,
        chara_id="1",
        chara_id2="2",
    )


def _marker_icon(face_x: int, color: tuple[int, int, int, int]) -> Image.Image:
    img = Image.new("RGBA", (160, 136), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle((face_x - 2, 0, face_x + 2, 135), fill=color)
    return img


def _marker_x_positions(img: Image.Image, color: tuple[int, int, int]) -> list[int]:
    pixels = img.load()
    positions: list[int] = []
    for y in range(img.height):
        for x in range(img.width):
            r, g, b, a = pixels[x, y]
            if a > 0 and r >= color[0] and g >= color[1] and b >= color[2]:
                positions.append(x)
    return positions


def test_bonds_honor_background_uses_left_and_right_halves() -> None:
    left_bg = Image.new("RGBA", (180, 80), (10, 20, 200, 255))
    right_bg = Image.new("RGBA", (180, 80), (220, 210, 20, 255))

    image = compose_full_honor_image_from_loaded_assets(
        _bonds_request(),
        {
            "bonds_bg": left_bg,
            "bonds_bg2": right_bg,
        },
    )

    assert image is not None
    assert image.getpixel((89, 40)) == (10, 20, 200, 255)
    assert image.getpixel((92, 40)) == (10, 20, 200, 255)
    assert image.getpixel((93, 40)) == (220, 210, 20, 255)


def test_bonds_honor_places_faces_in_each_half_for_main_and_sub_slots() -> None:
    for main, expected_left, expected_right in ((True, 80, 300), (False, 60, 120)):
        size = (380, 80) if main else (180, 80)
        image = compose_full_honor_image_from_loaded_assets(
            _bonds_request(main=main),
            {
                "bonds_bg": Image.new("RGBA", size, (20, 20, 20, 255)),
                "bonds_bg2": Image.new("RGBA", size, (30, 30, 30, 255)),
                "chara_icon_1": _marker_icon(80, (255, 0, 0, 255)),
                "chara_icon_2": _marker_icon(80, (0, 255, 0, 255)),
            },
        )

        assert image is not None
        red_xs = _marker_x_positions(image, (240, 0, 0))
        green_xs = _marker_x_positions(image, (0, 240, 0))
        assert red_xs
        assert green_xs
        assert min(red_xs) <= expected_left <= max(red_xs)
        assert min(green_xs) <= expected_right <= max(green_xs)


def test_bonds_honor_mask_defines_the_badge_silhouette() -> None:
    """The mask is what ``img.putalpha(mask.split()[3])`` used to do, now expressed as
    Painter.push_mask (alpha multiply / Skia's DstIn). It runs over an OPAQUE background, so the
    badge's alpha must come out as the mask's alpha exactly — including under the chara icons,
    whose anti-aliased edges must not eat into it."""
    mask = Image.new("RGBA", (380, 80), (0, 0, 0, 0))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 379, 79), radius=16, fill=(255, 255, 255, 255))

    image = compose_full_honor_image_from_loaded_assets(
        _bonds_request(main=True),
        {
            "bonds_bg": Image.new("RGBA", (380, 80), (10, 20, 200, 255)),
            "bonds_bg2": Image.new("RGBA", (380, 80), (220, 210, 20, 255)),
            "chara_icon_1": _marker_icon(80, (255, 0, 0, 255)),
            "chara_icon_2": _marker_icon(80, (0, 255, 0, 255)),
            "mask_img": mask,
        },
    )

    assert image is not None
    assert image.getpixel((0, 0))[3] == 0  # corner cut away by the mask
    assert image.getpixel((190, 40))[3] == 255  # centre kept
    # the icons sit at the bottom of the badge; their edges must not punch holes in it
    assert image.getpixel((70, 79))[3] == 255
    assert image.getpixel((310, 79))[3] == 255


def _asset_ref(path: Path) -> AssetImageRef:
    stat = path.stat()
    with Image.open(path) as image:
        return AssetImageRef(
            path=path,
            size=image.size,
            mode=image.mode,
            mtime_ns=stat.st_mtime_ns,
            file_size=stat.st_size,
        )


def _walk_ir(node):
    yield node
    for child in node.get("children", ()):
        yield from _walk_ir(child)


def test_bonds_honor_lazy_sources_lower_to_asset_only_resize_then_clip_ir(tmp_path, monkeypatch) -> None:
    import src.sekai.skia_renderer.canvas as canvas_mod

    assets = {
        "bonds_bg": Image.new("RGBA", (180, 80), (20, 40, 160, 255)),
        "bonds_bg2": Image.new("RGBA", (180, 80), (180, 120, 20, 255)),
        "chara_icon_1": _marker_icon(80, (255, 0, 0, 255)),
        "chara_icon_2": _marker_icon(80, (0, 255, 0, 255)),
        "mask_img": Image.new("RGBA", (180, 80), (255, 255, 255, 255)),
        "frame_img": Image.new("RGBA", (180, 80), (255, 255, 255, 128)),
        "lv_img": Image.new("RGBA", (14, 14), (255, 255, 255, 180)),
    }
    refs = {}
    for key, image in assets.items():
        path = tmp_path / f"{key}.png"
        image.save(path)
        refs[key] = _asset_ref(path)

    monkeypatch.setattr(canvas_mod, "ASSETS_BASE_DIR", tmp_path)
    request = HonorRequest(
        honor_type="bonds",
        honor_rarity="middle",
        honor_level=2,
        is_main_honor=False,
        chara_id="1",
        chara_id2="2",
    )
    canvas = build_honor_badge_canvas(request, refs)
    assert canvas is not None

    builder, mem_images = build_canvas_ir(canvas, export_format="png")
    scene = builder.build()
    nodes = list(_walk_ir(scene["root"]))
    images = [node for node in nodes if node.get("type") == "Image"]

    assert mem_images == {}
    assert images
    assert all(not node["path"].startswith("mem:") for node in images)
    assert all("source_rect" not in node for node in images)
    assert any(node.get("blend") == "paste_lerp" for node in images)
    assert sum(node.get("clip", {}).get("kind") == "rect" for node in nodes if node.get("type") == "Group") >= 4
    masked_groups = [node for node in nodes if node.get("type") == "Group" and node.get("mask")]
    assert len(masked_groups) == 1
    assert [child["type"] for child in masked_groups[0]["children"]] == ["UnitySubscene"]


def _character_honor(**extra) -> HonorRequest:
    return HonorRequest(
        honor_type="normal",
        group_type="character",
        honor_rarity="highest",
        honor_level=14,
        is_main_honor=True,
        **extra,
    )


def test_normal_honor_without_700_layers_ignores_them_and_matches_legacy() -> None:
    base = Image.new("RGBA", (380, 80), (10, 20, 30, 255))
    legacy = compose_full_honor_image_from_loaded_assets(_character_honor(), {"honor_img": base})
    with_none = compose_full_honor_image_from_loaded_assets(
        _character_honor(), {"honor_img": base, "word_img": None, "medal_img": None}
    )
    assert legacy is not None
    assert with_none is not None
    assert legacy.tobytes() == with_none.tobytes()


def test_main_normal_honor_centres_word_and_stretches_medal_to_its_slot_rect() -> None:
    base = Image.new("RGBA", (380, 80), (0, 0, 0, 255))
    word = Image.new("RGBA", (100, 20), (255, 0, 0, 255))
    medal = Image.new("RGBA", (48, 48), (0, 255, 0, 255))
    image = compose_full_honor_image_from_loaded_assets(
        _character_honor(word_img_path="word.png", medal_img_path="medal.png"),
        {"honor_img": base, "word_img": word, "medal_img": medal},
    )
    assert image is not None
    # word: 100x20 centred on 380x80 -> (140, 30)..(240, 50)
    assert image.getpixel((190, 40)) == (255, 0, 0, 255)
    assert image.getpixel((139, 40)) == (0, 0, 0, 255)
    # medal: UIPartsHonorMedal stretches it to 64x72 at the top-left (main slot)
    assert image.getpixel((0, 0)) == (0, 255, 0, 255)
    assert image.getpixel((63, 71)) == (0, 255, 0, 255)
    assert image.getpixel((64, 40)) == (0, 0, 0, 255)
    assert image.getpixel((30, 72)) == (0, 0, 0, 255)


def test_word_is_main_slot_only_and_never_on_birthday_honors() -> None:
    base = Image.new("RGBA", (180, 80), (0, 0, 0, 255))
    word = Image.new("RGBA", (100, 20), (255, 0, 0, 255))
    sub = compose_full_honor_image_from_loaded_assets(
        HonorRequest(honor_type="normal", group_type="character", is_main_honor=False, word_img_path="word.png"),
        {"honor_img": base, "word_img": word},
    )
    assert sub is not None
    assert sub.getpixel((90, 40)) == (0, 0, 0, 255)
    birthday = compose_full_honor_image_from_loaded_assets(
        HonorRequest(honor_type="birthday", group_type="birthday", is_main_honor=True, word_img_path="word.png"),
        {"honor_img": base, "word_img": word},
    )
    assert birthday is not None
    assert birthday.getpixel((90, 40)) == (0, 0, 0, 255)


def _game_bonds_request(*, main: bool) -> HonorRequest:
    return HonorRequest(
        honor_type="bonds",
        honor_rarity="middle",
        honor_level=0,
        is_main_honor=main,
        chara_id="1",
        chara_id2="2",
        bonds_color="#ff0000",
        bonds_color2="#0000ff",
    )


def test_game_bonds_honor_tints_sliced_backgrounds_with_unit_colours() -> None:
    for main, width in ((True, 380), (False, 180)):
        image = compose_full_honor_image_from_loaded_assets(
            _game_bonds_request(main=main),
            {
                "bonds_bg": Image.new("RGBA", (width, 80), (0, 255, 0, 255)),
                "bonds_bg2": Image.new("RGBA", (width, 80), (0, 255, 0, 255)),
            },
        )
        assert image is not None
        assert image.size == (width, 80)
        left = image.getpixel((40, 40))
        right = image.getpixel((width - 40, 40))
        assert left[0] > 150
        assert left[1] < 60
        assert left[2] < 60
        assert right[2] > 150
        assert right[0] < 60
        assert right[1] < 60
        assert image.getpixel((0, 0))[3] < 20  # outside the pill sprite


def test_bonds_colours_fall_back_to_the_background_character() -> None:
    from src.sekai.honor.widget import bonds_unit_color

    assert bonds_unit_color("#33AAEE", None) == (0x33, 0xAA, 0xEE, 255)
    assert bonds_unit_color(None, "static/honor/bonds/2_sub.png") == (0xFF, 0xDD, 0x44, 255)
    assert bonds_unit_color(None, "custom.png") is None


def test_game_bonds_sub_slot_masks_each_character_to_its_half() -> None:
    full = Image.new("RGBA", (160, 136), (255, 0, 0, 255))
    full2 = Image.new("RGBA", (160, 136), (0, 255, 0, 255))
    image = compose_full_honor_image_from_loaded_assets(
        _game_bonds_request(main=False),
        {
            "bonds_bg": Image.new("RGBA", (180, 80), (0, 0, 0, 255)),
            "bonds_bg2": Image.new("RGBA", (180, 80), (0, 0, 0, 255)),
            "chara_icon_1": full,
            "chara_icon_2": full2,
        },
    )
    assert image is not None
    assert image.getpixel((40, 40))[:3] == (255, 0, 0)
    assert image.getpixel((140, 40))[:3] == (0, 255, 0)
    # the left stencil ends at x 103.55 and the right one starts at 76.5: right (drawn later) wins
    assert image.getpixel((90, 40))[:3] == (0, 255, 0)
