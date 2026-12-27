"""Helpers of the custom-profile renderer that run without any game font or asset."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from src.sekai.profile.custom_profile.renderer import (
    PNGRenderer,
    TMPSpriteQuad,
    composite_tmp_sprite_quad,
    tmp_field_corners,
)
import src.sekai.profile.custom_profile.skia as skia_mod
from src.sekai.profile.custom_profile.tmp_sprites import (
    TMP_SPRITE_CHARACTERS,
    TMP_SPRITE_GLYPHS,
    TMP_SPRITE_SHEET_SIZE,
    TMPSpriteRef,
    tmp_color32_multiply,
    tmp_sprite_sheet_rgba,
    tmp_sprite_uv_rect,
    tmp_sprite_vertex_color,
)


def _renderer(tmp_path: Path, resources: dict) -> PNGRenderer:
    fonts = tmp_path / "fonts"
    assets = tmp_path / "asset" / "jp-assets" / "startapp" / "custom_profile"
    fonts.mkdir(exist_ok=True)
    assets.mkdir(parents=True, exist_ok=True)
    return PNGRenderer(
        masterdata=None,
        assets=assets,
        fonts=fonts,
        resources=resources,
        tmp_font_metadata=None,
        shape_sprite_dir=None,
        unity_ui_sprite_dir=None,
        profile_context={},
        region="jp",
    )


# --- TMP sprites (EmojiOne) -------------------------------------------------------------------


def test_sprite_ref_resolves_its_character_and_glyph() -> None:
    ref = TMPSpriteRef(0)
    assert ref.character is TMP_SPRITE_CHARACTERS[0]
    assert ref.glyph is TMP_SPRITE_GLYPHS[TMP_SPRITE_CHARACTERS[0].glyph]


def test_color32_multiply_matches_tmp_byte_rounding() -> None:
    assert tmp_color32_multiply(255, 255) == 255
    assert tmp_color32_multiply(255, 0) == 0
    assert tmp_color32_multiply(128, 128) == 64  # (128/255)^2 * 255 = 64.25, truncated


def test_sprite_vertex_color_alpha_and_tint_rules() -> None:
    white = TMPSpriteRef(0)
    # An opaque sprite takes the text's base alpha; <alpha> alone does not fade it.
    assert tmp_sprite_vertex_color(white, (10, 20, 30, 40), 255) == (255, 255, 255, 255)
    assert tmp_sprite_vertex_color(white, (10, 20, 30, 40), 200) == (255, 255, 255, 200)
    # A sprite alpha below the base alpha is limited by the vertex alpha.
    faded = TMPSpriteRef(0, color=(255, 255, 255, 100))
    assert tmp_sprite_vertex_color(faded, (0, 0, 0, 60), 255) == (255, 255, 255, 60)
    assert tmp_sprite_vertex_color(faded, (0, 0, 0, 160), 255) == (255, 255, 255, 100)
    # tint=1 multiplies by the vertex colour per channel.
    tinted = TMPSpriteRef(0, color=(255, 128, 255, 255), tint=True)
    assert tmp_sprite_vertex_color(tinted, (255, 128, 0, 255), 255) == (255, 64, 0, 255)


def test_sprite_uv_rect_flips_the_bottom_left_rect() -> None:
    glyph = TMP_SPRITE_GLYPHS[0]
    x, y, width, height = glyph.rect
    left, top, right, bottom = tmp_sprite_uv_rect(glyph)
    assert (left, right) == (x, x + width)
    assert (top, bottom) == (TMP_SPRITE_SHEET_SIZE[1] - y - height, TMP_SPRITE_SHEET_SIZE[1] - y)


def test_sprite_sheet_inflates_to_rgba_and_has_visible_sprites() -> None:
    raw = tmp_sprite_sheet_rgba()
    width, height = TMP_SPRITE_SHEET_SIZE
    assert len(raw) == width * height * 4
    assert raw is tmp_sprite_sheet_rgba()  # inflated once
    sheet = Image.frombytes("RGBA", TMP_SPRITE_SHEET_SIZE, raw)
    assert sheet.crop(tmp_sprite_uv_rect(TMP_SPRITE_GLYPHS[0])).getchannel("A").getextrema()[1] == 255


def _quad(color=(255, 255, 255, 255), size=40.0, origin=(10.0, 10.0)) -> TMPSpriteQuad:
    x, y = origin
    return TMPSpriteQuad(
        source_rect=tmp_sprite_uv_rect(TMP_SPRITE_GLYPHS[0]),
        top_left=(x, y),
        top_right=(x + size, y),
        bottom_left=(x, y + size),
        color=color,
    )


def test_sprite_quad_composites_the_sheet_region_with_its_colour() -> None:
    canvas = Image.new("RGBA", (60, 60), (0, 0, 0, 0))
    composite_tmp_sprite_quad(canvas, _quad())
    assert canvas.getbbox() is not None
    left, top, right, bottom = canvas.getchannel("A").getbbox()
    assert min(left, top) >= 10
    assert max(right, bottom) <= 50

    tinted = Image.new("RGBA", (60, 60), (0, 0, 0, 0))
    composite_tmp_sprite_quad(tinted, _quad(color=(255, 0, 0, 255)))
    pixels = np.asarray(tinted)
    assert pixels[..., 1].max() == 0
    assert pixels[..., 2].max() == 0
    assert pixels[..., 0].max() > 0


def test_sprite_quad_skips_degenerate_and_offscreen_quads() -> None:
    canvas = Image.new("RGBA", (60, 60), (0, 0, 0, 0))
    composite_tmp_sprite_quad(canvas, _quad(size=0.0))
    composite_tmp_sprite_quad(canvas, _quad(origin=(200.0, 200.0)))
    assert canvas.getbbox() is None


# --- glyph field geometry ---------------------------------------------------------------------


def _char(**pads):
    return SimpleNamespace(
        top_left_x=0.0,
        top_left_y=10.0,
        top_right_x=10.0,
        top_right_y=10.0,
        bottom_left_x=0.0,
        bottom_left_y=0.0,
        bottom_right_x=10.0,
        bottom_right_y=0.0,
        raw_left_x=1.0,
        raw_right_x=9.0,
        raw_top_y=9.0,
        raw_bottom_y=1.0,
        vertex_padding=2.0,
        **pads,
    )


def test_field_corners_are_the_quad_without_a_separate_quad_padding() -> None:
    assert tmp_field_corners(_char()) == ((0.0, 10.0), (10.0, 10.0), (10.0, 0.0), (0.0, 0.0))


def test_field_corners_extend_a_tighter_quad_to_the_field_padding() -> None:
    # The quad was padded by 1 on each side; the field needs 2, so it grows by 1 everywhere.
    tl, tr, br, bl = tmp_field_corners(_char(quad_pad_x=1.0, quad_pad_y=1.0))
    assert tl == (-1.0, 11.0)
    assert tr == (11.0, 11.0)
    assert br == (11.0, -1.0)
    assert bl == (-1.0, -1.0)


def test_field_corners_keep_an_empty_quad() -> None:
    char = _char(quad_pad_x=0.0, quad_pad_y=0.0)
    char.raw_right_x = char.raw_left_x
    assert tmp_field_corners(char)[0] == (0.0, 10.0)


def test_field_bilinear_sampling_is_zero_outside_the_field() -> None:
    field = np.array([[1.0, 1.0], [1.0, 1.0]], dtype=np.float32)
    cols = np.array([0.0, 0.5, -0.5, -2.0, 3.0])
    rows = np.array([0.0, 0.5, 0.0, 0.0, 0.0])
    sampled = PNGRenderer._sample_field_bilinear(field, cols, rows)
    assert sampled[0] == 1.0
    assert sampled[1] == 1.0
    assert sampled[2] == 0.5
    assert sampled[3] == 0.0
    assert sampled[4] == 0.0


# --- TotalPower: current event limit ----------------------------------------------------------


def test_event_total_power_limit_prefers_the_resolved_value(tmp_path: Path) -> None:
    assert _renderer(tmp_path, {"currentEventTotalPowerLimit": "350000"}).current_event_total_power_limit() == 350000
    assert _renderer(tmp_path, {"currentEventTotalPowerLimit": "n/a"}).current_event_total_power_limit() is None


def test_event_total_power_limit_from_the_running_event(tmp_path: Path) -> None:
    resources = {
        "events": [
            "not an event",
            {"id": 1, "startAt": 0, "aggregateAt": 100},
            {"id": 2, "startAt": 200, "aggregateAt": 300},
        ],
        "eventTotalPowerLimits": [{"eventId": 1, "upperTotalPower": 111}, {"eventId": 2, "upperTotalPower": 222}],
    }
    renderer = _renderer(tmp_path, resources)
    assert renderer.current_event_total_power_limit(now_ms=50) == 111
    assert renderer.current_event_total_power_limit(now_ms=250) == 222
    assert renderer.current_event_total_power_limit(now_ms=150) is None


def test_event_total_power_limit_needs_both_tables_and_a_matching_row(tmp_path: Path) -> None:
    assert _renderer(tmp_path, {"events": []}).current_event_total_power_limit(now_ms=0) is None
    resources = {"events": [{"id": 3, "startAt": 0, "aggregateAt": 10}], "eventTotalPowerLimits": [{"eventId": 4}]}
    assert _renderer(tmp_path, resources).current_event_total_power_limit(now_ms=5) is None


# --- PNG header helpers -----------------------------------------------------------------------


def test_png_size_helpers_read_ihdr_only(tmp_path: Path) -> None:
    path = tmp_path / "a.png"
    Image.new("RGBA", (7, 3)).save(path)
    data = path.read_bytes()
    assert skia_mod._png_bytes_size(data) == (7, 3)
    assert skia_mod._png_bytes_size(b"GIF89a" + data[6:]) is None
    assert skia_mod._png_header_size(path) == (7, 3)
    assert skia_mod._png_header_size(tmp_path / "missing.png") is None
    (tmp_path / "bad.png").write_bytes(b"not a png")
    assert skia_mod._png_header_size(tmp_path / "bad.png") is None
