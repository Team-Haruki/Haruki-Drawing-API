from io import BytesIO
import json
from pathlib import Path

from PIL import Image, ImageChops
import pytest

try:
    import haruki_skia_renderer as _native
except ImportError:  # pragma: no cover - native CI job exercises this file
    _native = None

from src.sekai.profile.custom_profile.badge_lighting import (
    BADGE_DIFFUSE_SCALE,
    apply_badge_lighting,
    badge_specular_png,
)
from src.sekai.profile.custom_profile.renderer import PROFILE_RENDER_VIEW_H, PROFILE_RENDER_VIEW_W, PNGRenderer
import src.sekai.profile.custom_profile.skia as skia_mod
from src.sekai.skia_renderer.canvas import REQUIRED_NATIVE_IR_CAPABILITY


def _specular() -> Image.Image:
    return Image.open(BytesIO(badge_specular_png())).convert("RGB")


def test_specular_map_is_the_resting_light_of_the_badge_normal_map() -> None:
    specular = _specular()
    assert specular.size == (256, 256)
    red, green, blue = specular.split()
    assert ImageChops.difference(red, green).getbbox() is None
    assert ImageChops.difference(red, blue).getbbox() is None
    assert red.getextrema() == (0, 215)


def test_badge_lighting_scales_diffuse_and_adds_specular_keeping_alpha() -> None:
    source = Image.new("RGBA", (256, 256), (200, 100, 0, 255))
    source.putpixel((0, 0), (200, 100, 0, 0))
    lit = apply_badge_lighting(source)
    specular = _specular()
    for xy in ((128, 128), (40, 200), (0, 0)):
        s = specular.getpixel(xy)[0]
        expected = tuple(min(255, round(value * BADGE_DIFFUSE_SCALE) + s) for value in (200, 100, 0))
        assert lit.getpixel(xy)[:3] == expected
    assert lit.getpixel((0, 0))[3] == 0
    assert lit.getpixel((128, 128))[3] == 255


def _renderer(tmp_path: Path) -> tuple[PNGRenderer, Path]:
    badge = tmp_path / "asset" / "jp-assets" / "startapp" / "can_badge" / "badge.png"
    badge.parent.mkdir(parents=True)
    pattern = Image.new("RGBA", (180, 180))
    pattern.putdata([((x * 7) % 256, (y * 5) % 256, (x + y) % 256, 255) for y in range(180) for x in range(180)])
    pattern.save(badge)
    resources = {
        "customProfileCollectionResources": {
            2000: {"id": 2000, "customProfileResourceCollectionType": "can_badge", "imagePath": str(badge)}
        }
    }
    renderer = PNGRenderer(
        masterdata=None,
        assets=tmp_path / "asset" / "jp-assets" / "startapp" / "custom_profile",
        fonts=tmp_path / "fonts",
        resources=resources,
        tmp_font_metadata=None,
        shape_sprite_dir=None,
        unity_ui_sprite_dir=None,
        profile_context={},
        region="jp",
        clip_canvas_transform=True,
        canvas_w=int(PROFILE_RENDER_VIEW_W),
        canvas_h=int(PROFILE_RENDER_VIEW_H),
        origin_x=PROFILE_RENDER_VIEW_W / 2.0,
        origin_y=PROFILE_RENDER_VIEW_H / 2.0,
    )
    return renderer, badge


@pytest.mark.skipif(
    _native is None
    or getattr(_native, "IR_CAPABILITY", 0) < REQUIRED_NATIVE_IR_CAPABILITY
    or getattr(_native, "ASSET_INFO_CAPABILITY", 0) < 1,
    reason="current native custom-profile renderer is required",
)
def test_can_badge_native_matches_pillow_lighting(tmp_path: Path, monkeypatch) -> None:
    renderer, _badge = _renderer(tmp_path)
    card = {
        "seq": 1,
        "customProfileCard": {
            "collections": [
                {
                    "id": 2000,
                    "targetId": 1,
                    "objectData": {
                        "visible": True,
                        "layer": 1,
                        "position": {"x": 0, "y": 0},
                        "scale": {"x": 1, "y": 1},
                        "rotation": {"z": 0, "w": 1},
                    },
                }
            ]
        },
    }
    monkeypatch.setattr(skia_mod, "ASSETS_BASE_DIR", tmp_path)
    monkeypatch.setattr(skia_mod, "load_native_renderer", lambda: _native)

    ir_json, mem_images, report = skia_mod._build_scene(renderer, card)
    assert report.complete
    scene = json.loads(ir_json)
    blends = [node.get("blend") for node in _walk(scene["root"]) if node["type"] == "Image"]
    assert "plus" in blends

    native = Image.open(BytesIO(_native.render_scene(ir_json, mem_images)["image_bytes"])).convert("RGBA")
    pillow = renderer.render_card(card).convert("RGBA")
    diff = ImageChops.difference(pillow.convert("RGB"), native.convert("RGB"))
    histogram = diff.histogram()
    pixels = native.width * native.height * 3
    mean = sum(value * histogram[channel * 256 + value] for channel in range(3) for value in range(256)) / pixels
    assert mean <= 0.5, mean
    # The badge (anchored at the canvas centre) got the light: brighter than 0.96 * its source.
    centre = (native.width // 2, native.height // 2)
    unlit = Image.open(_badge).convert("RGB").getpixel((90, 90))
    lit = native.getpixel(centre)[:3]
    assert all(value - round(source * BADGE_DIFFUSE_SCALE) >= 20 for value, source in zip(lit, unlit, strict=True))
    assert all(abs(a - b) <= 3 for a, b in zip(lit, pillow.getpixel(centre)[:3], strict=True))


def _walk(node: dict):
    yield node
    for child in node.get("children", ()):
        yield from _walk(child)
