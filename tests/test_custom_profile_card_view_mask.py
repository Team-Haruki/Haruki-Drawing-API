from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops
import pytest

try:
    import haruki_skia_renderer as _native
except ImportError:  # pragma: no cover - native CI job exercises this file
    _native = None

from src.sekai.profile.custom_profile.card_view_mask import card_view_mask_pngs
import src.sekai.profile.custom_profile.skia as skia_mod
from src.sekai.skia_renderer.canvas import REQUIRED_NATIVE_IR_CAPABILITY

SIZE = (2048, 909)
SCALE = (2048 / 1830, 909 / 813)


def _alpha(png: bytes) -> Image.Image:
    return Image.open(BytesIO(png)).getchannel("A")


def test_card_view_mask_rounds_only_the_four_corners() -> None:
    graphic, stencil = (_alpha(png) for png in card_view_mask_pngs(SIZE, SCALE))
    w, h = SIZE
    for corner in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        assert stencil.getpixel(corner) == 0
        assert graphic.getpixel(corner) == 0
    for inside in ((w // 2, 0), (0, h // 2), (w // 2, h // 2), (27, 27), (w - 28, h - 28)):
        assert stencil.getpixel(inside) == 255
        assert graphic.getpixel(inside) == 255
    # The stencil is hard (alpha clip at 0.001); the graphic keeps the sprite's soft edge.
    assert set(stencil.getdata()) == {0, 255}
    assert any(0 < value < 255 for value in graphic.getdata())
    # Each corner clips a ~22 px radius (the sprite's own corners differ by a few texels).
    quads = [
        stencil.crop(box) for box in ((0, 0, 40, 40), (w - 40, 0, w, 40), (0, h - 40, 40, h), (w - 40, h - 40, w, h))
    ]
    assert all(60 < quad.histogram()[0] < 100 for quad in quads)


def test_card_view_mask_ignores_corner_quads_smaller_than_a_pixel() -> None:
    graphic, stencil = (_alpha(png) for png in card_view_mask_pngs((1, 1), (1 / 1830, 1 / 813)))
    assert stencil.getpixel((0, 0)) == 255
    assert graphic.getpixel((0, 0)) == 255


@pytest.mark.skipif(
    _native is None
    or getattr(_native, "IR_CAPABILITY", 0) < REQUIRED_NATIVE_IR_CAPABILITY
    or getattr(_native, "ASSET_INFO_CAPABILITY", 0) < 1,
    reason="current native custom-profile renderer is required",
)
def test_card_view_mask_native_matches_pillow(tmp_path: Path, monkeypatch) -> None:
    from tests.test_custom_profile_badge_lighting import _renderer

    renderer, _badge = _renderer(tmp_path)
    monkeypatch.setattr(skia_mod, "ASSETS_BASE_DIR", tmp_path)
    monkeypatch.setattr(skia_mod, "load_native_renderer", lambda: _native)
    card = {"seq": 1, "customProfileCard": {}}

    ir_json, mem_images, report = skia_mod._build_scene(renderer, card)
    assert report.complete
    assert set(mem_images) == skia_mod.CARD_VIEW_MEM_KEYS
    native = Image.open(BytesIO(_native.render_scene(ir_json, mem_images)["image_bytes"])).convert("RGBA")
    pillow = renderer.render_card(card).convert("RGBA")

    assert ImageChops.difference(native, pillow).getbbox() is None
    assert native.getpixel((0, 0)) == (0, 0, 0, 0)
    assert native.getpixel((1024, 454)) == (255, 255, 255, 255)
