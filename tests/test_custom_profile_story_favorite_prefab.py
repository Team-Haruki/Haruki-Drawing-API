from io import BytesIO
import json
import math
from pathlib import Path
import re
import shutil

from PIL import Image, ImageChops, ImageDraw
import pytest

try:
    import haruki_skia_renderer as _native
except ImportError:  # pragma: no cover - native CI job exercises this file
    _native = None

from src.core.pillow_telemetry import (
    begin_pillow_touch_scope,
    end_pillow_touch_scope,
    take_pillow_touch_snapshot,
)
from src.sekai.profile.custom_profile.general_prefab import (
    GeneralAssetImageOp,
    GeneralSpriteOp,
    GeneralTextOp,
    GeneralViewportOp,
    PillowGeneralPrefabAdapter,
    build_general_prefab_display_list,
    story_favorite_asset_key,
)
from src.sekai.profile.custom_profile.renderer import (
    GENERAL_NATIVE_SIZES,
    GENERAL_PREFAB_PALETTE,
    PROFILE_RENDER_VIEW_H,
    PROFILE_RENDER_VIEW_W,
    NativeContent,
    PNGRenderer,
)
import src.sekai.profile.custom_profile.skia as skia_mod
from src.sekai.skia_renderer.canvas import REQUIRED_NATIVE_IR_CAPABILITY
from src.sekai.skia_renderer.ir_builder import IRBuilder, clip_pillow_rrect


def _write_pattern(path: Path, size: tuple[int, int], seed: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", size)
    image.putdata(
        [
            (
                (x * 17 + seed) % 256,
                (y * 29 + seed * 3) % 256,
                (x * 7 + y * 11 + seed * 5) % 256,
                96 + (x * 5 + y * 3 + seed) % 160,
            )
            for y in range(size[1])
            for x in range(size[0])
        ]
    )
    image.save(path)


def _make_renderer(
    tmp_path: Path,
    *,
    stories: object,
    story_resources: dict[str, dict[str, object]] | None = None,
) -> PNGRenderer:
    fonts = tmp_path / "fonts"
    assets = tmp_path / "asset" / "cn-assets" / "startapp" / "custom_profile"
    sprites = tmp_path / "unity-sprites"
    fonts.mkdir(parents=True, exist_ok=True)
    assets.mkdir(parents=True, exist_ok=True)
    for index, (name, size) in enumerate(
        (
            ("bg_base_wh", (13, 9)),
            ("bg_base_r16_wh", (64, 64)),
            ("bg_base_round_vertical_h6_wh", (8, 16)),
            ("bg_base_round_vertical_h8_wh", (10, 18)),
        )
    ):
        _write_pattern(sprites / f"{name}.png", size, index + 1)
    return PNGRenderer(
        masterdata=None,
        assets=assets,
        fonts=fonts,
        resources={"storyFavoriteResources": story_resources or {}},
        tmp_font_metadata=None,
        shape_sprite_dir=None,
        unity_ui_sprite_dir=sprites,
        profile_context={"userStoryFavorites": stories},
    )


def _story_display_list(renderer: PNGRenderer, stories: list[object]):
    adapter = PillowGeneralPrefabAdapter(renderer.general_font, renderer.paste_unity_sprite, renderer.open_rgba)
    return build_general_prefab_display_list(
        "StoryFavorite",
        size=GENERAL_NATIVE_SIZES["StoryFavorite"],
        profile_context=renderer.profile_context,
        labels=renderer.general_labels(),
        metrics=adapter,
        palette=GENERAL_PREFAB_PALETTE,
        asset_paths={
            story_favorite_asset_key(story): renderer.story_favorite_image_path(story)
            for story in stories
            if isinstance(story, dict)
        },
        story_favorite_resources=renderer.story_favorite_resources,
    )


def test_story_favorite_empty_list_draws_header_and_empty_text(tmp_path: Path) -> None:
    renderer = _make_renderer(tmp_path, stories=[])

    display_list = _story_display_list(renderer, [])
    image = renderer.render_general_story_favorite()

    assert display_list is not None
    texts = [op.text for op in display_list.ops if isinstance(op, GeneralTextOp)]
    assert texts == [renderer.general_text("story_favorite_title"), renderer.general_text("not_set")]
    line = next(op for op in display_list.ops if isinstance(op, GeneralSpriteOp))
    assert line.rect == (40.0, 64.0, 868.8, 68.0)
    assert image is not None
    assert image.size == (909, 813)


def test_story_favorite_list_view_cells_fallback_and_scrollbar(tmp_path: Path) -> None:
    banner = tmp_path / "asset" / "cn-assets" / "startapp" / "event_story" / "banner.png"
    _write_pattern(banner, (97, 53), 17)
    stories: list[object] = [
        {"shareNo": share_no, "storyType": "event_story", "storyId": story_id, "comment": f"Fallback {story_id}"}
        for share_no, story_id in zip(range(9, 0, -1), range(101, 110), strict=True)
    ]
    stories.insert(3, "invalid row")
    story_resources: dict[str, dict[str, object]] = {
        "event_story:109": {"title": "Banner", "imagePath": banner.as_posix()},
        "event_story:108": {"title": "Cloud title without a banner"},
    }
    renderer = _make_renderer(tmp_path, stories=stories, story_resources=story_resources)

    display_list = _story_display_list(renderer, stories)

    assert display_list is not None
    viewport = next(op for op in display_list.ops if isinstance(op, GeneralViewportOp))
    assert viewport.offset == (25.0, 66.95)
    assert viewport.viewport_size == (859, 746)
    banner_op = viewport.children[0]
    assert isinstance(banner_op, GeneralAssetImageOp)
    assert banner_op.rect == pytest.approx((15.0, 33.0, 418.0, 205.0))
    # Second cell (no banner): the neutral plate in the right column with the cloud title.
    plate = viewport.children[1]
    assert isinstance(plate, GeneralSpriteOp)
    assert plate.rect == pytest.approx((442.0, 33.0, 845.0, 205.0))
    assert any(isinstance(op, GeneralTextOp) and op.text == "Cloud title without a banner" for op in viewport.children)
    # Nine stories = five rows (904 px of list content) > the 696 px viewport: the scrollbar shows.
    assert [op.name for op in display_list.ops[-2:]] == ["bg_base_round_vertical_h6_wh", "bg_base_round_vertical_h8_wh"]
    assert renderer.render_general_story_favorite() is not None


def test_story_favorite_banner_cell_is_the_stretched_banner(tmp_path: Path) -> None:
    banner = tmp_path / "asset" / "cn-assets" / "startapp" / "event_story" / "banner.png"
    _write_pattern(banner, (97, 53), 23)
    story = {"shareNo": 1, "storyType": "event_story", "storyId": 10}
    renderer = _make_renderer(
        tmp_path,
        stories=[story],
        story_resources={"event_story:10": {"title": "Banner", "imagePath": banner.as_posix()}},
    )

    display_list = _story_display_list(renderer, [story])

    assert display_list is not None
    viewport = next(op for op in display_list.ops if isinstance(op, GeneralViewportOp))
    assert viewport.children == (
        GeneralAssetImageOp(
            "story_favorite:event_story:10",
            renderer.story_favorite_image_path(story),
            pytest.approx((15.0, 33.0, 418.0, 205.0)),
            sampling="bilinear",
            resource_policy="required",
        ),
    )
    # One row fits the viewport: no scrollbar.
    assert not any(isinstance(op, GeneralSpriteOp) and "vertical" in op.name for op in display_list.ops)


def test_story_favorite_non_list_preserves_noop_contract(tmp_path: Path) -> None:
    renderer = _make_renderer(tmp_path, stories={"storyId": 10})

    assert renderer.render_general_story_favorite() is None


class _NativeMetricsStub:
    def text_bbox(self, text, font, size):
        return 0.0, 0.0, float(len(text) * size) * 0.55, float(size)

    def text_placement(self, op):
        align = {"l": "left", "m": "center", "r": "right"}[(op.anchor or "la")[0]]
        return align, float(op.pos[1] + op.size)


def _native_story_scene(tmp_path: Path):
    builder = IRBuilder(
        2048,
        909,
        assets_base_dir=str(tmp_path),
        font_dir=str(tmp_path),
        default_font="unused.ttf",
        bold_font="unused.ttf",
    )
    return builder, skia_mod._SceneAssembler(builder, (2048, 909), 128 * 1024 * 1024)


def _walk_ir(node):
    yield node
    for child in node.get("children", ()):
        yield from _walk_ir(child)


def _rgb_diff_metrics(reference: Image.Image, rendered: Image.Image) -> tuple[float, int]:
    histogram = ImageChops.difference(reference, rendered).convert("RGB").histogram()
    channel_pixels = reference.width * reference.height * 3
    mean = sum(value * histogram[channel * 256 + value] for channel in range(3) for value in range(256))
    mean /= channel_pixels
    threshold = channel_pixels * 0.99
    cumulative = 0
    for value in range(256):
        cumulative += sum(histogram[channel * 256 + value] for channel in range(3))
        if cumulative >= threshold:
            return mean, value
    return mean, 255


@pytest.mark.skipif(
    _native is None
    or getattr(_native, "IR_CAPABILITY", 0) < REQUIRED_NATIVE_IR_CAPABILITY
    or getattr(_native, "TEXT_METRICS_CAPABILITY", 0) < 1,
    reason="UnitySubscene + native text metrics renderer is required",
)
def test_story_favorite_category_only_fixture_is_native_pixel_pure(tmp_path: Path, monkeypatch) -> None:
    """Exercise banner, fallback cell, and scroll without retaining a complete profile request."""

    font_source = (
        Path(__file__).resolve().parent.parent
        / "data"
        / "asset"
        / "cn-assets"
        / "startapp"
        / "custom_profile"
        / "font"
        / "FOT-RodinNTLGPro-DB.ttf"
    )
    if not font_source.is_file():
        pytest.skip("Custom Profile General font fixture is unavailable")
    font_path = tmp_path / "fonts" / font_source.name
    font_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(font_source, font_path)

    banner = tmp_path / "asset" / "cn-assets" / "startapp" / "event_story" / "banner.png"
    _write_pattern(banner, (97, 53), 37)
    stories: list[dict[str, object]] = [
        {
            "shareNo": share_no,
            "storyType": "event_story",
            "storyId": story_id,
            "comment": f"Category {story_id}",
        }
        for share_no, story_id in zip(range(9, 0, -1), range(201, 210), strict=True)
    ]
    renderer = _make_renderer(
        tmp_path,
        stories=stories,
        story_resources={
            "event_story:209": {"title": "Banner", "imagePath": banner.as_posix()},
            "event_story:208": {"title": "Fallback without banner"},
        },
    )
    renderer.fonts = font_path.parent
    renderer.image_resource_for = lambda kind, item: {"fileName": "StoryFavorite"}
    renderer.record_native_audit = lambda *args: None

    angle = 8.0
    object_data = {
        "visible": True,
        "position": {"x": 44.5, "y": -18.25},
        "scale": {"x": 0.74, "y": 0.81},
        "rotation": {
            "z": math.sin(math.radians(angle) / 2.0),
            "w": math.cos(math.radians(angle) / 2.0),
        },
    }
    content = NativeContent(1, "general", {"id": 1}, object_data)
    renderer.native_card_ref = lambda card: {}
    renderer.build_native_contents = lambda card: [content]

    natural = renderer.render_general_story_favorite()
    assert natural is not None
    prepared = renderer.prepare_transformed_layer(
        (natural, (natural.width / 2.0, natural.height / 2.0)),
        object_data,
        "general",
        False,
    )
    assert prepared is not None
    pillow_image = Image.new(
        "RGBA",
        (int(PROFILE_RENDER_VIEW_W), int(PROFILE_RENDER_VIEW_H)),
        (255, 255, 255, 255),
    )
    pillow_image.alpha_composite(prepared.image, prepared.xy)

    monkeypatch.setattr(skia_mod, "ASSETS_BASE_DIR", tmp_path)
    token = begin_pillow_touch_scope()
    try:
        ir_json, mem_images, report = skia_mod._build_scene(renderer, {})
        native_result = _native.render_scene(ir_json, mem_images)
        pillow_touches = take_pillow_touch_snapshot()
    finally:
        end_pillow_touch_scope(token)

    assert report.complete
    assert report.classifications_by_kind == {"general": {"native": 1}}
    assert mem_images == {}
    assert b"mem:" not in ir_json
    assert pillow_touches.counts == {}
    scene = json.loads(ir_json)
    nodes = list(_walk_ir(scene["root"]))
    assert any(node.get("clip", {}).get("kind") == "rect" for node in nodes)
    assert any(
        node.get("type") == "SlicedImage" and str(node.get("path", "")).endswith("bg_base_round_vertical_h6_wh.png")
        for node in nodes
    )
    assert any(
        node.get("type") == "SlicedImage" and str(node.get("path", "")).endswith("bg_base_round_vertical_h8_wh.png")
        for node in nodes
    )

    native_image = Image.open(BytesIO(native_result["image_bytes"])).convert("RGBA")
    mean, p99 = _rgb_diff_metrics(pillow_image, native_image)
    assert mean <= 2.0, (mean, p99)
    assert p99 <= 30, (mean, p99)
    assert ImageChops.difference(pillow_image.getchannel("A"), native_image.getchannel("A")).getbbox() is None


def test_story_favorite_native_emitter_clips_banners_to_the_list_viewport(
    tmp_path: Path,
    monkeypatch,
) -> None:
    banner = tmp_path / "asset" / "cn-assets" / "startapp" / "event_story" / "banner.png"
    _write_pattern(banner, (97, 53), 29)
    story = {"shareNo": 1, "storyType": "event_story", "storyId": 10}
    renderer = _make_renderer(
        tmp_path,
        stories=[story],
        story_resources={"event_story:10": {"title": "Banner", "imagePath": banner.as_posix()}},
    )
    renderer.image_resource_for = lambda kind, item: {"fileName": "StoryFavorite"}
    renderer.general_font_path = lambda: tmp_path / "font.ttf"
    (tmp_path / "font.ttf").touch()
    content = NativeContent(
        1,
        "general",
        {"id": 1},
        {"visible": True, "position": {}, "scale": {"x": 1, "y": 1}, "rotation": {}},
    )
    builder, scene = _native_story_scene(tmp_path)
    monkeypatch.setattr(skia_mod, "ASSETS_BASE_DIR", tmp_path)
    monkeypatch.setattr(
        skia_mod._NativeGeneralTextMetrics,
        "create",
        staticmethod(lambda font_path, **_kwargs: _NativeMetricsStub()),
    )

    assert skia_mod._emit_native_general(renderer, content, scene) == "native"
    assert scene.mem_images == {}
    nodes = list(_walk_ir(builder.build()["root"]))
    viewport = next(node for node in nodes if node.get("clip", {}).get("kind") == "rect")
    images = [node for node in _walk_ir(viewport) if node["type"] == "Image"]
    assert len(images) == 1
    assert images[0]["sampling"] == "linear"
    assert not any(node.get("clip", {}).get("kind") == "pillow_rrect" for node in nodes)


@pytest.mark.parametrize(("size", "radius"), [((31, 23), 7), ((403, 112), 10), ((12, 12), 99)])
def test_native_discrete_rounded_mask_matches_pillow(tmp_path: Path, size: tuple[int, int], radius: int) -> None:
    native = pytest.importorskip("haruki_skia_renderer")
    builder = IRBuilder(
        size[0],
        size[1],
        assets_base_dir=str(tmp_path),
        font_dir=str(tmp_path),
        default_font="unused.ttf",
        bold_font="unused.ttf",
    )
    with builder.group(size=size, clip=clip_pillow_rrect(radius)):
        builder.rect((0, 0), size, fill=(255, 255, 255, 255))

    result = native.render_scene(json.dumps(builder.build()).encode(), {})
    actual = Image.open(BytesIO(result["image_bytes"])).convert("RGBA").getchannel("A")
    expected = Image.new("L", size, 0)
    ImageDraw.Draw(expected).rounded_rectangle(
        (0, 0, size[0] - 1, size[1] - 1),
        radius=radius,
        fill=255,
    )
    assert actual.tobytes() == expected.tobytes()


@pytest.mark.parametrize(
    ("builder_limits", "message"),
    [
        ({"max_node_pixels": 100}, "pillow_rrect mask 20x20 (400 pixels) exceeds limit 100"),
        (
            {"max_scene_bytes": 4_000},
            "pillow_rrect mask construction requires 3200 bytes; only 2400 bytes remain",
        ),
    ],
)
def test_native_discrete_rounded_mask_obeys_scene_limits(
    tmp_path: Path,
    builder_limits: dict[str, int],
    message: str,
) -> None:
    native = pytest.importorskip("haruki_skia_renderer")
    builder = IRBuilder(
        20,
        20,
        assets_base_dir=str(tmp_path),
        font_dir=str(tmp_path),
        default_font="unused.ttf",
        bold_font="unused.ttf",
        **builder_limits,
    )
    with builder.group(size=(20, 20), clip=clip_pillow_rrect(4)):
        builder.rect((0, 0), (20, 20), fill=(255, 255, 255, 255))

    with pytest.raises(RuntimeError, match=re.escape(message)):
        native.render_scene(json.dumps(builder.build()).encode(), {})


def test_story_favorite_without_banner_can_use_existing_native_general_primitives(
    tmp_path: Path,
    monkeypatch,
) -> None:
    renderer = _make_renderer(
        tmp_path,
        stories=[{"shareNo": 1, "storyType": "event_story", "storyId": 1, "comment": "Fallback"}],
    )
    renderer.image_resource_for = lambda kind, item: {"fileName": "StoryFavorite"}
    renderer.general_font_path = lambda: tmp_path / "font.ttf"
    (tmp_path / "font.ttf").touch()
    content = NativeContent(
        1,
        "general",
        {"id": 1},
        {"visible": True, "position": {}, "scale": {"x": 1, "y": 1}, "rotation": {}},
    )
    builder, scene = _native_story_scene(tmp_path)
    monkeypatch.setattr(skia_mod, "ASSETS_BASE_DIR", tmp_path)
    monkeypatch.setattr(
        skia_mod._NativeGeneralTextMetrics,
        "create",
        staticmethod(lambda font_path, **_kwargs: _NativeMetricsStub()),
    )

    assert skia_mod._emit_native_general(renderer, content, scene) == "native"
    assert scene.mem_images == {}
    nodes = list(_walk_ir(builder.build()["root"]))
    assert any(node["type"] == "UnitySubscene" for node in nodes)
    assert not any(node.get("sampling") == "pillow_lanczos" for node in nodes)
