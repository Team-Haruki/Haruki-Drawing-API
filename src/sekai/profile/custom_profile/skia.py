"""Progressive native Render-IR path for ``/profile/custom-profile-card``.

The Unity card JSON remains the layout carrier. Asset-backed ``UnityImage`` and ``SdfShape``
elements lower directly to Rust/Skia without a Pillow decode or NumPy raster; decorative text
uses native ``SdfQuad`` shading, and normal/birthday/bonds/empty honors reuse the shared
``HonorBadgeBox`` asset-backed subtree inside an isolated native subscene. Shared General/Card
display lists replay native ``SlicedImage``/sprite/Text/viewport/card operations with strict Rust
font metrics and Pillow-compatible Lanczos stages. Plain dynamic-font TMP text emits native IR Text;
outlined dynamic TMP uses shared local gray fields, native SdfQuad shading and isolated text-layer resizes.
Rotated/static TMP and HonorDeck content also use native primitives. Unsupported visible
content is marked unresolved without invoking the legacy compositor. A scene coverage
report rejects any visible missing/unresolved element before Rust runs, so ``backend=skia``
cannot mean "successfully encoded a partial card".

Honor dimensions come from the native asset-info API. An older wheel falls back to an explicitly
telemetried Pillow header probe, so compatibility cannot masquerade as native-pure.

Parity-critical mirrors of the Pillow path:
- Unrotated, unscaled layers are pasted at ROUNDED integer positions (the ``angle ~ 0`` branch of
  ``prepare_canvas_clipped_transformed_layer``); the scene emits those as plain integer-placed
  images with no Transform, so they stay pixel-crisp instead of drifting subpixel.
- Hybrid minification (combined scale < ~0.98) keeps the Python two-step BICUBIC pre-resize;
  ``UnityImage`` performs the same two sequential dimension rounds natively.
- Decorative direct-raster TMP texts draw onto full-canvas PIL layers exactly as in
  ``render_card``; consecutive runs accumulate on one layer and flush in z-order.

Fail-open: this function NEVER raises — every failure records exactly one outcome and returns
``None`` so the route falls back to Pillow, which raises the canonical user-visible errors.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
import hashlib
import json
import logging
import math
from pathlib import Path
import sys
import threading
import time
from typing import TYPE_CHECKING, Any

from src.sekai.base.render_errors import RenderContentTooLargeError
from src.sekai.profile.custom_profile.collection_prefab import (
    OmikujiAssetOp,
    OmikujiRectOp,
    OmikujiTextOp,
    build_omikuji_display_list,
    omikuji_text,
)
from src.sekai.profile.custom_profile.diagnostics import capture_safe_exception, persist_custom_profile_diagnostic
from src.sekai.profile.custom_profile.general_prefab import (
    GeneralPrefabDisplayList,
    GeneralPrefabOp,
    GeneralSpriteChoiceOp,
)
from src.sekai.profile.custom_profile.renderer import (
    STATIC_IMAGE_CONTENT_KINDS,
    DirectSdfAtlasQuad,
    DirectSdfFontQuad,
    TMPSpriteQuad,
    data_alpha,
)
from src.sekai.profile.custom_profile.tmp_sprites import TMP_SPRITE_SHEET_SIZE, tmp_sprite_sheet_rgba
from src.sekai.skia_renderer.ir_builder import clip_pillow_rrect

_OMIKUJI_FONT_IR_NAME = "custom_profile_omikuji"
_CARD_SAMPLING_MAP = {
    "nearest": "nearest",
    "bilinear": "linear",
    "bicubic": "catmull_rom",
    "lanczos": "pillow_lanczos",
}
_GENERAL_SAMPLING_MAP = {
    "nearest": "nearest",
    "bilinear": "linear",
    "bicubic": "catmull_rom",
    "lanczos": "catmull_rom",
}

if TYPE_CHECKING:
    from PIL import Image

from src.core.image_payload import EncodedImagePayload
from src.core.pillow_telemetry import (
    PILLOW_TOUCH_CUSTOM_PROFILE_MEM_RASTER,
    record_pillow_touch,
)
from src.sekai.base.render_errors import CONTENT_TOO_LARGE, RENDER_ERROR_CODE_ATTR
from src.sekai.base.utils import AssetImageRef, ImageSource, run_in_pool
from src.sekai.honor.assets import resolve_honor_assets
from src.sekai.honor.model import HonorRequest
from src.sekai.honor.widget import build_honor_badge_canvas
from src.sekai.profile.custom_profile.badge_lighting import BADGE_DIFFUSE_SCALE, badge_specular_png
from src.sekai.profile.custom_profile.card_prefab import (
    CardAlphaMaskOp,
    CardCoverArtOp,
    CardDisplayList,
    CardRectOp,
    CardSpriteOp,
    CardTextOp,
    unity_preserve_aspect_rect,
)
from src.sekai.profile.custom_profile.card_view_mask import card_view_mask_pngs
from src.sekai.profile.custom_profile.general_prefab import (
    GENERAL_FONT_EB,
    GeneralAssetImageOp,
    GeneralFontRef,
    GeneralRoundedRectOp,
    GeneralSpriteOp,
    GeneralTextOp,
    GeneralViewportOp,
    build_general_prefab_display_list,
    story_favorite_asset_key,
)
from src.sekai.profile.custom_profile.general_ui_sprites import general_ui_sprite_png
from src.sekai.profile.custom_profile.honor_deck_prefab import (
    build_honor_deck_plan,
    honor_deck_request_candidates,
)
from src.sekai.profile.custom_profile.limits import ensure_raster_size
from src.sekai.profile.custom_profile.renderer import (
    CHARA_LIST,
    GENERAL_DECK_CARD_RENDER_SIZE,
    GENERAL_MUSIC_DIFFICULTIES,
    GENERAL_NATIVE_SIZES,
    GENERAL_PREFAB_PALETTE,
    PROFILE_CARD_VIEW_H,
    PROFILE_CARD_VIEW_W,
    PROFILE_RENDER_VIEW_H,
    PROFILE_RENDER_VIEW_W,
    SHAPE_NATIVE_OUTLINE_FILL_RATIO_FACTOR,
    LayerTransformInputs,
    PNGRenderer,
    bool_from_profile,
    content_data_id,
    hex_to_rgba,
    honor_customization_from,
    int_or_none,
    unity_tint_rgba,
)
from src.sekai.profile.custom_profile.svg import unity_rotation_degrees
from src.sekai.profile.custom_profile.tmp_text_prefab import build_simple_tmp_text_display_list
from src.sekai.profile.model import CustomProfileCardRenderRequest
from src.sekai.skia_renderer.canvas import load_native_renderer, payload_from_native, skia_plot_enabled
from src.sekai.skia_renderer.ir_builder import IRBuilder, image_tint
from src.sekai.skia_renderer.render_stats import (
    OUTCOME_DISABLED,
    OUTCOME_ERROR,
    OUTCOME_FALLBACK,
    OUTCOME_SKIA,
    backend_for_outcome,
    record_native_metrics,
    record_render,
    record_scene_completeness,
)
from src.sekai.skia_renderer.subtree import NativeSubtree, NativeSubtreeError, lower_canvas_subtree
from src.settings import (
    ASSETS_BASE_DIR,
    DEFAULT_BOLD_FONT,
    DEFAULT_FONT,
    FONT_DIR,
    JPG_QUALITY,
)

logger = logging.getLogger("custom_profile.draw.perf")

# /render-stats + the ``backend=`` log field key. Like honor and chart, this scene is hand-built
# (no plot.py tree exists to hand to render_canvas_payload), so it records its own outcome —
# exactly one per attempt.
CUSTOM_PROFILE_ENDPOINT = "custom_profile_card"

# Mirror of prepare_transformed_layer's branch thresholds (renderer.py): the exact-integer paste
# branch triggers at angle % 360 ~ 0; the minification carve-out keeps PIL resize semantics.
_ANGLE_EPS = 1.0e-9
_MIN_SCALE_FOLD = 0.98
_REQUIRED_NATIVE_ASSET_INFO_CAPABILITY = 1
_REQUIRED_NATIVE_TEXT_METRICS_CAPABILITY = 1
_NATIVE_GENERAL_PREFABS = frozenset(
    {
        "X",
        "EditUserName",
        "Comment",
        "TotalPower",
        "MultiLive",
        "ChallengeLive",
        "CharacterRankAndChallengeStage",
        "CharacterRankAndChallengeStageScroll",
        "MusicClearInfo",
        "MusicClearSelectTabInfo",
        "StoryFavorite",
    }
)
_GENERAL_FONT_IR_NAME = "custom_profile_general"
_GENERAL_EB_FONT_IR_NAME = "custom_profile_general_eb"
# Resource-path marker for a package-embedded sprite (general_ui_sprites), resolved at emit time.
_EMBEDDED_GENERAL_SPRITE = "embedded-general:"
_EMBEDDED_CARD_SPRITE = "embedded.card."
_NATIVE_CARD_GENERAL_PREFABS = frozenset({"LeaderCard", "Deck"})


def _element_label(content: Any) -> str:
    """Kind and master IDs of one element, without anything the player wrote."""
    item = getattr(content, "item", None) or {}
    label = f"{content.kind}:{content_data_id(content.kind, item)}"
    target_id = int_or_none(item.get("targetId"))
    return f"{label}/{target_id}" if target_id else label


# A card names at most this many elements that could not be drawn in its log line.
_MAX_LOGGED_ISSUES = 8


@dataclass(slots=True)
class CustomProfileSceneReport:
    elements_total: int = 0
    visible_elements: int = 0
    native_elements: int = 0
    hybrid_elements: int = 0
    noop_elements: int = 0
    hidden_elements: int = 0
    missing_elements: int = 0
    unresolved_elements: int = 0
    mem_images: int = 0
    mem_bytes: int = 0
    classifications_by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    # Master IDs ("collection:1000/183") of the first elements that could not be drawn.
    issues: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        classified_visible = (
            self.native_elements
            + self.hybrid_elements
            + self.noop_elements
            + self.missing_elements
            + self.unresolved_elements
        )
        return (
            self.visible_elements == classified_visible
            and self.elements_total == self.visible_elements + self.hidden_elements
            and self.missing_elements == 0
            and self.unresolved_elements == 0
        )

    def observe(self, content: Any, classification: str) -> None:
        resolved_classification = (
            classification
            if classification
            in {
                "hidden",
                "native",
                "hybrid",
                "noop",
                "missing",
                "unresolved",
            }
            else "unresolved"
        )
        kind_bucket = self.classifications_by_kind.setdefault(str(content.kind), {})
        kind_bucket[resolved_classification] = kind_bucket.get(resolved_classification, 0) + 1
        if resolved_classification == "hidden":
            self.hidden_elements += 1
            return
        self.visible_elements += 1
        counter = {
            "native": "native_elements",
            "hybrid": "hybrid_elements",
            "noop": "noop_elements",
            "missing": "missing_elements",
            "unresolved": "unresolved_elements",
        }.get(resolved_classification, "unresolved_elements")
        setattr(self, counter, getattr(self, counter) + 1)
        if resolved_classification in {"missing", "unresolved"} and len(self.issues) < _MAX_LOGGED_ISSUES:
            self.issues.append(_element_label(content))

    def metrics(self) -> dict[str, Any]:
        issues_by_kind: dict[str, dict[str, int]] = {}
        for kind, classifications in self.classifications_by_kind.items():
            missing = int(classifications.get("missing", 0))
            unresolved = int(classifications.get("unresolved", 0))
            if missing or unresolved:
                issues_by_kind[kind] = {"missing": missing, "unresolved": unresolved}
        return {
            "complete": int(self.complete),
            "elements_total": self.elements_total,
            "visible_elements": self.visible_elements,
            "native_elements": self.native_elements,
            "hybrid_elements": self.hybrid_elements,
            "noop_elements": self.noop_elements,
            "hidden_elements": self.hidden_elements,
            "missing_elements": self.missing_elements,
            "unresolved_elements": self.unresolved_elements,
            "mem_images": self.mem_images,
            "mem_bytes": self.mem_bytes,
            "issues_by_kind": issues_by_kind,
            "classifications_by_kind": {
                kind: dict(sorted(counts.items())) for kind, counts in sorted(self.classifications_by_kind.items())
            },
        }

    def native_metrics(self) -> dict[str, int]:
        return {
            "custom_profile_complete": int(self.complete),
            "custom_profile_visible_elements": self.visible_elements,
            "custom_profile_native_elements": self.native_elements,
            "custom_profile_hybrid_elements": self.hybrid_elements,
            "custom_profile_noop_elements": self.noop_elements,
            "custom_profile_mem_images": self.mem_images,
            "custom_profile_mem_bytes": self.mem_bytes,
        }


def _record(
    outcome: str,
    payload: EncodedImagePayload | None = None,
    *,
    error_stage: str | None = None,
) -> None:
    """Record one render attempt for /render-stats and tag the request context.

    Mirrors ``skia_renderer.canvas._record`` / ``honor.skia._record``: this path cannot reuse the
    canvas helper, so it records through the same public primitives instead.
    """
    record_render(CUSTOM_PROFILE_ENDPOINT, outcome, error_stage=error_stage)
    _tag_backend(outcome, payload)
    if payload is not None:
        record_native_metrics(payload.native_metrics)


def _new_builder(
    width: int,
    height: int,
    *,
    general_font_path: Path | None = None,
    general_eb_font_path: Path | None = None,
) -> IRBuilder:
    # export_format is HARDCODED png: the route pins PNG (the card is RGBA with real
    # transparency), regardless of the global EXPORT_IMAGE_FORMAT.
    return IRBuilder(
        width,
        height,
        assets_base_dir=str(ASSETS_BASE_DIR),
        font_dir=str(FONT_DIR),
        default_font=DEFAULT_FONT,
        bold_font=DEFAULT_BOLD_FONT,
        extra_fonts=_general_extra_fonts(general_font_path, general_eb_font_path),
        export_format="png",
        jpg_quality=JPG_QUALITY,
        max_node_pixels=sys.maxsize,
        max_scene_bytes=sys.maxsize,
    )


def _general_extra_fonts(general: Path | None, general_eb: Path | None) -> dict[str, str] | None:
    """IR font names for the GeneralContentView DB face and, when deployed, the EB face."""

    if general is None:
        return None
    fonts = {_GENERAL_FONT_IR_NAME: str(general)}
    fonts[_GENERAL_EB_FONT_IR_NAME] = str(general_eb if general_eb is not None else general)
    return fonts


def _general_eb_font(renderer: Any) -> Path | None:
    eb_font_path_for = getattr(renderer, "general_eb_font_path", None)
    return eb_font_path_for() if callable(eb_font_path_for) else None


class _SceneAssembler:
    """Accumulates the z-ordered element scene: mem rasters + Transform placements."""

    def __init__(self, builder: IRBuilder, canvas_size: tuple[int, int], max_mem_bytes: int) -> None:
        self.builder = builder
        self.canvas_size = canvas_size
        self.max_mem_bytes = max(1, int(max_mem_bytes))
        self.mem_bytes = 0
        # RGBA raw 3-tuples plus A8 raw-buffer 6-tuples (capability 9) share the registry.
        self.mem_images: dict[str, tuple] = {}
        self._direct_layer: Image.Image | None = None
        self._sprite_sheet_ref: str | None = None

    def _reserve_mem(self, byte_count: int) -> None:
        total = self.mem_bytes + max(0, int(byte_count))
        if total > self.max_mem_bytes:
            raise RenderContentTooLargeError(
                f"custom profile native scene would retain {total} raw bytes; limit is {self.max_mem_bytes}"
            )
        self.mem_bytes = total

    def _mem_ref(self, image: Image.Image) -> str:
        record_pillow_touch(PILLOW_TOUCH_CUSTOM_PROFILE_MEM_RASTER)
        rgba = image if image.mode == "RGBA" else image.convert("RGBA")
        self._reserve_mem(rgba.width * rgba.height * 4)
        key = f"m{len(self.mem_images)}"
        self.mem_images[key] = (rgba.width, rgba.height, rgba.tobytes())
        return f"mem:{key}"

    def direct_layer(self) -> Image.Image:
        """The accumulating full-canvas layer for decorative direct-raster texts."""
        if self._direct_layer is None:
            from .pillow_runtime import Image

            self._direct_layer = Image.new("RGBA", self.canvas_size, (0, 0, 0, 0))
        return self._direct_layer

    def flush_direct_layer(self) -> None:
        """Emit the accumulated direct-raster layer as one identity-placed image (keeps z-order:
        called before any transformed element is emitted on top of it)."""
        if self._direct_layer is None:
            return
        ref = self._mem_ref(self._direct_layer)
        self.builder.image(ref, (0, 0), self.canvas_size, sampling="linear")
        self._direct_layer = None

    def emit_sdf_quads(self, quads) -> bool:
        """Atomically accept native scalar fields or asset-backed glyph descriptors."""
        from .float_field import FloatField
        from .gray_field import GrayField

        quads = tuple(quads)
        asset_types = (DirectSdfAtlasQuad, DirectSdfFontQuad, TMPSpriteQuad)
        # Asset-backed glyphs may be mixed with field quads (TMP underline / highlight fields).
        if any(
            not isinstance(quad, asset_types) and not isinstance(getattr(quad, "field", None), (GrayField, FloatField))
            for quad in quads
        ):
            return False
        if any(not isinstance(quad, asset_types) for quad in quads):
            self.flush_direct_layer()
        for quad in quads:
            if isinstance(quad, TMPSpriteQuad):
                self._emit_sprite_quad(quad)
                continue
            if isinstance(quad, asset_types):
                self._emit_asset_sdf_quad(quad)
                continue
            field = quad.field
            pixels = field.pixels
            stride = field.width * (4 if isinstance(field, FloatField) else 1)
            self._reserve_mem(stride * field.height)
            key = f"m{len(self.mem_images)}"
            self.mem_images[key] = (
                field.width,
                field.height,
                stride,
                "f32le" if isinstance(field, FloatField) else "a8",
                "unpremul",
                pixels,
            )
            scalars = quad.scalars
            underlay = None
            if scalars.underlay is not None:
                u = scalars.underlay
                underlay = {
                    "color": list(u.color),
                    "scale": u.scale,
                    "w": u.w,
                    "shift": [u.shift_x, u.shift_y],
                }

            def emit(pos):
                self.builder.sdf_quad(
                    pos,
                    f"mem:{key}",
                    scalars.face_color,
                    scalars.face_scale,
                    scalars.face_w,
                    scalars.alpha,
                    underlay,
                )

            rotation = getattr(quad, "rotation", 0.0)
            if rotation:
                width, height = quad.rotated_size
                with self.builder.raster_subscene(
                    natural_size=(width, height),
                    pos=(quad.left, quad.top),
                    dst_size=(width, height),
                    sampling="nearest",
                ):
                    with self.builder.unity_subscene(
                        size=field.size,
                        anchor=(width / 2, height / 2),
                        object_scale=(1, 1),
                        post_scale=(1, 1),
                        rotation=-rotation,
                    ):
                        emit((0, 0))
            else:
                emit((quad.left, quad.top))

        return True

    def embedded_sprite_ref(self, name: str) -> str:
        """``mem:`` reference of a package-embedded general-prefab sprite (encoded PNG bytes)."""

        key = f"embedded.general.{name}"
        if key not in self.mem_images:
            data = general_ui_sprite_png(name)
            if data is None:
                raise KeyError(f"no embedded general-prefab sprite: {name}")
            self.mem_images[key] = data
        return f"mem:{key}"

    def _emit_sprite_quad(self, quad: TMPSpriteQuad) -> None:
        """A TextMeshPro/Sprite quad: the EmojiOne sheet region, multiplied by the vertex colour."""

        if self._sprite_sheet_ref is None:
            width, height = TMP_SPRITE_SHEET_SIZE
            self._reserve_mem(width * height * 4)
            key = f"m{len(self.mem_images)}"
            self.mem_images[key] = (width, height, tmp_sprite_sheet_rgba())
            self._sprite_sheet_ref = f"mem:{key}"
        if quad.color[3] == 0:
            return
        left, top, right, bottom = quad.source_rect
        tint = None if quad.color == (255, 255, 255, 255) else image_tint(quad.color, "multiply")
        with self.builder.transform(quad.affine()):
            self.builder.image(
                self._sprite_sheet_ref,
                (0, 0),
                (right - left, bottom - top),
                source_rect=(left, top, right, bottom),
                sampling="linear_mipmap",
                tint=tint,
            )

    def _emit_asset_sdf_quad(self, quad) -> None:
        """Emit one asset/font-backed glyph."""

        scalars = quad.scalars
        underlay = None
        if scalars.underlay is not None:
            u = scalars.underlay
            underlay = {
                "color": list(u.color),
                "scale": u.scale,
                "w": u.w,
                "shift": [u.shift_x, u.shift_y],
            }
        if isinstance(quad, DirectSdfFontQuad):
            asset_path = _relative_asset_path(quad.font_path)
            if asset_path is None:
                raise ValueError("custom profile TMP source font is outside the configured asset root")
            resolved_path = (ASSETS_BASE_DIR / asset_path).resolve(strict=True)
            font_name = f"custom_profile_sdf_{hashlib.sha256(str(resolved_path).encode()).hexdigest()[:16]}"
            self.builder.register_extra_font(font_name, resolved_path)
            self.builder.sdf_font_quad(
                font_name=font_name,
                codepoint=quad.codepoint,
                sample_size=quad.sample_size,
                bbox=quad.bbox,
                padding=quad.padding,
                crop_padding=quad.crop_padding,
                field_size=quad.field_size,
                spread=quad.spread,
                pos=(quad.left, quad.top),
                size=quad.size,
                affine=quad.affine,
                face_color=scalars.face_color,
                face_scale=scalars.face_scale,
                face_w=scalars.face_w,
                alpha=scalars.alpha,
                underlay=underlay,
            )
            return
        if isinstance(quad, DirectSdfAtlasQuad):
            asset_path = _relative_asset_path(quad.atlas_path)
            if asset_path is None:
                raise ValueError("custom profile TMP atlas is outside the configured asset root")
            self.builder.sdf_atlas_quad(
                path=asset_path,
                atlas_size=quad.atlas_size,
                crop=quad.crop,
                field_size=quad.field_size,
                pos=(quad.left, quad.top),
                size=quad.size,
                affine=quad.affine,
                face_color=scalars.face_color,
                face_scale=scalars.face_scale,
                face_w=scalars.face_w,
                alpha=scalars.alpha,
                underlay=underlay,
            )

    def emit_layer(self, layer: Image.Image, inputs: LayerTransformInputs, renderer: PNGRenderer) -> None:
        from src.sekai.base.paint_types import RasterResample

        """Place one element layer.

        Unrotated elements (the overwhelming majority — note position_scale is ~1.118 in the
        service target, so almost every element carries scale) reproduce the Pillow sequence
        exactly: the two-step BICUBIC pre-resize in Python, then a rounded integer-position
        paste — pixel-parity by construction. Only ROTATED elements go through a Transform
        matrix (Pillow resamples those anyway; the single native pass replaces its resize +
        rotate + 2x supersample, under the relaxed rotated-content parity budget), with the
        minification carve-out keeping PIL's kernel-scaling resize semantics.
        """
        self.flush_direct_layer()
        pivot = inputs.pivot
        sx = inputs.object_scale[0] * inputs.position_scale[0]
        sy = inputs.object_scale[1] * inputs.position_scale[1]
        angle = inputs.angle % 360.0
        rotated = abs(angle) >= _ANGLE_EPS

        if not rotated or min(sx, sy) < _MIN_SCALE_FOLD:
            # Two SEPARATE sequential resizes, exactly like prepare_transformed_layer (combining
            # them changes pixels; the Pillow path is the parity baseline).
            osx, osy = inputs.object_scale
            if not math.isclose(osx, 1.0, rel_tol=0.0, abs_tol=0.0) or not math.isclose(
                osy, 1.0, rel_tol=0.0, abs_tol=0.0
            ):
                new_w = max(1, round(layer.width * osx))
                new_h = max(1, round(layer.height * osy))
                layer = renderer.resize_layer_for_transform(layer, (new_w, new_h), RasterResample.BICUBIC)
                pivot = (pivot[0] * osx, pivot[1] * osy)
            psx, psy = inputs.position_scale
            if abs(psx - 1.0) >= 1.0e-6 or abs(psy - 1.0) >= 1.0e-6:
                new_w = max(1, round(layer.width * psx))
                new_h = max(1, round(layer.height * psy))
                layer = renderer.resize_layer_for_transform(layer, (new_w, new_h), RasterResample.BICUBIC)
                pivot = (pivot[0] * psx, pivot[1] * psy)
            sx = sy = 1.0

        ax, ay = inputs.anchor
        if not rotated:
            # Pillow's angle~0 branch pastes at rounded integer positions; mirror it so
            # unrotated content stays crisp (a float Transform would resample subpixel).
            ref = self._mem_ref(layer)
            self.builder.image(ref, (round(ax - pivot[0]), round(ay - pivot[1])), layer.size, sampling="linear")
            return

        theta = math.radians(angle)
        cos_t = math.cos(theta)
        sin_t = math.sin(theta)
        px, py = pivot
        matrix = (
            cos_t * sx,
            -sin_t * sy,
            ax - cos_t * sx * px + sin_t * sy * py,
            sin_t * sx,
            cos_t * sy,
            ay - sin_t * sx * px - cos_t * sy * py,
        )
        ref = self._mem_ref(layer)
        with self.builder.transform(matrix):
            self.builder.image(ref, (0, 0), layer.size, sampling="catmull_rom")


def _direct_text_quads(renderer: PNGRenderer, content: Any, max_field_bytes: int):
    """SdfQuad records for a decorative direct-raster text element, or None.

    Mirrors render_content_direct_on_card's outer gates, then asks the shared seam
    (prepare_direct_sdf_quads — shared layout and native gray8 warp) for the per-glyph
    fields/scalars. None falls through to the Pillow-parity raster branches.
    """
    if content.kind != "text" or not content.object_data.get("visible", False):
        return None
    if not renderer.tmp_decorative_direct_raster:
        return None
    if renderer.text_layout != "tmp" or renderer.tmp_text_render_mode != "sdf":
        return None
    if not (getattr(renderer, "tmp_direct_rich_text", False) or renderer.is_decorative_text_item(content.item)):
        return None
    try:
        return renderer.prepare_direct_sdf_quads(content.item, content.object_data, max_field_bytes=max_field_bytes)
    except ValueError:
        # Preserve the bounded sparse path for oversized glyph geometry. Normal-sized
        # text retains the audited scalar-field shading and rotation order.
        quads = _deferred_text_quads(renderer, content, max_field_bytes)
        if quads is None:
            raise
        return quads


def _deferred_text_quads(renderer: PNGRenderer, content: Any, max_field_bytes: int):
    return renderer.prepare_direct_sdf_quads(
        content.item,
        content.object_data,
        max_field_bytes=max_field_bytes,
        defer_static_atlas=True,
        defer_dynamic_font=True,
    )


def _is_direct_text_candidate(renderer: PNGRenderer, content: Any) -> bool:
    """Check the direct-text gates without allocating the full-canvas scratch layer."""

    return (
        content.kind == "text"
        and bool(content.object_data.get("visible", False))
        and renderer.tmp_decorative_direct_raster
        and renderer.text_layout == "tmp"
        and renderer.tmp_text_render_mode == "sdf"
        and (getattr(renderer, "tmp_direct_rich_text", False) or renderer.is_decorative_text_item(content.item))
    )


def _emit_native_simple_tmp_text(renderer: PNGRenderer, content: Any, scene: _SceneAssembler) -> bool:
    """Emit the strictly plain TMP subset as source-font Skia Text nodes.

    Python remains the TMP layout oracle; no Pillow/NumPy glyph field, local RGBA surface,
    resize, or ``mem:`` transport is created. Rich/decorative/effected text returns ``False`` and
    continues through the sparse asset/font-backed glyph path.
    """

    if content.kind != "text" or not content.object_data.get("visible", False):
        return False
    display_list = build_simple_tmp_text_display_list(renderer, content.item, content.object_data)
    if display_list is None:
        return False
    try:
        font_path = display_list.font.path.resolve(strict=True)
    except OSError:
        return False
    if not font_path.is_file():
        return False
    font_name = f"custom_profile_tmp_{hashlib.sha256(str(font_path).encode()).hexdigest()[:16]}"

    # Register only after the display-list builder has completed every eligibility and layout
    # check. An unsupported text must leave the scene untouched before the strict fallback.
    scene.builder.register_extra_font(font_name, font_path)
    with scene.builder.transform(display_list.transform.matrix):
        for op in display_list.ops:
            scene.builder.text(
                op.text,
                op.pos,
                "default",
                op.size,
                align=op.align,
                baseline=op.baseline,
                fill=op.fill,
                letter_spacing=op.letter_spacing,
                font_name=font_name,
            )
    return True


def _emit_native_sdf_tmp_text(
    renderer: PNGRenderer, content: Any, scene: _SceneAssembler, *, direct_declined: bool = False
) -> bool:
    """Shade shared local TMP fields and compose/resize the finished text layer natively."""
    if content.kind != "text" or not content.object_data.get("visible", False):
        return False
    layer = renderer.prepare_tmp_sdf_text_layer(
        content.item, max_field_bytes=scene.max_mem_bytes - scene.mem_bytes, direct_declined=direct_declined
    )
    if layer is None:
        return False
    left, top, right, bottom = layer.crop
    natural = (right - left, bottom - top)
    scale = content.object_data.get("scale") or {}
    sx = float(scale.get("x") or 1.0)
    sy = float(scale.get("y") or sx or 1.0)
    psx, psy = renderer.position_scale_x, renderer.position_scale_y
    if not all(math.isfinite(v) and v != 0 for v in (sx, sy)) or not all(
        math.isfinite(v) and v > 0 for v in (psx, psy)
    ):
        return False
    # A negative object scale mirrors the text about its pivot, as Unity draws a negative
    # localScale. The layer is resized by the magnitude; the placing subscene flips it.
    mirror = (-1.0 if sx < 0 else 1.0, -1.0 if sy < 0 else 1.0)
    sx, sy = abs(sx), abs(sy)
    object_size = (max(1, round(natural[0] * sx)), max(1, round(natural[1] * sy)))
    final_size = (max(1, round(object_size[0] * psx)), max(1, round(object_size[1] * psy)))
    pivot = ((layer.layout.pivot[0] - left) * sx * psx, (layer.layout.pivot[1] - top) * sy * psy)
    angle = renderer.rotation_sign * unity_rotation_degrees(content.object_data.get("rotation", {}))
    ax, ay = renderer.unity_point(content.object_data.get("position", {}))
    scene.flush_direct_layer()

    def emit(pos):
        with scene.builder.raster_subscene(
            natural_size=object_size, pos=pos, dst_size=final_size, sampling="pillow_bicubic"
        ):
            with scene.builder.raster_subscene(
                natural_size=natural, pos=(0, 0), dst_size=object_size, sampling="pillow_bicubic"
            ):
                with scene.builder.group(offset=(-left, -top)):
                    if not scene.emit_sdf_quads(layer.glyphs):
                        raise ValueError("native text requires neutral glyph fields")

    if abs(angle % 360.0) < _ANGLE_EPS and mirror == (1.0, 1.0):
        emit((round(ax - pivot[0]), round(ay - pivot[1])))
    else:
        # The subscene turns and flips about its centre, so its anchor is the pivot plus
        # R(angle) * F(mirror) * (centre - pivot).
        theta = math.radians(angle)
        c, v = math.cos(theta), math.sin(theta)
        dx = mirror[0] * (final_size[0] / 2.0 - pivot[0])
        dy = mirror[1] * (final_size[1] / 2.0 - pivot[1])
        with scene.builder.unity_subscene(
            size=final_size,
            anchor=(ax + c * dx - v * dy, ay + v * dx + c * dy),
            object_scale=mirror,
            post_scale=(1.0, 1.0),
            rotation=angle,
        ):
            emit((0, 0))
    return True


def _relative_asset_path(path) -> str | None:
    try:
        return path.resolve().relative_to(ASSETS_BASE_DIR.resolve()).as_posix()
    except (AttributeError, ValueError):
        return None


def _native_asset_info(asset_path: str) -> dict[str, Any] | None:
    """Rust-side asset metadata, or ``None`` for an older wheel.

    A wheel claiming the capability but returning a malformed result is broken and raises; only
    a genuinely absent API returns ``None`` so the whole native scene can fail open before any
    Pillow header or pixel operation.
    """

    native = load_native_renderer()
    info_fn = getattr(native, "asset_image_info", None)
    capability = int(getattr(native, "ASSET_INFO_CAPABILITY", 0) or 0)
    if capability < _REQUIRED_NATIVE_ASSET_INFO_CAPABILITY or not callable(info_fn):
        return None
    info = dict(info_fn(str(ASSETS_BASE_DIR), asset_path))
    width = int(info.get("width", 0))
    height = int(info.get("height", 0))
    ensure_raster_size(
        (width, height),
        max_pixels=sys.maxsize,
        label=f"custom profile native asset {asset_path}",
    )
    if int(info.get("mtime_ns", 0)) < 0 or int(info.get("file_size", 0)) < 0:
        raise ValueError(f"native honor asset info returned an invalid file identity: {asset_path}")
    return info


def _header_only_asset_ref(path, asset_path: str) -> AssetImageRef:
    """Build the shared honor source strictly from Rust-side image metadata."""

    resolved = path.resolve(strict=True)
    if not resolved.is_file():
        raise ValueError(f"custom profile honor asset is not a regular file: {resolved}")
    native_info = _native_asset_info(asset_path)
    if native_info is None:
        raise _NativeAssetInfoUnavailable("native asset-info capability is required")
    return AssetImageRef(
        path=resolved,
        size=(int(native_info["width"]), int(native_info["height"])),
        mode=str(native_info.get("mode") or "RGBA"),
        mtime_ns=int(native_info.get("mtime_ns", 0)),
        file_size=int(native_info.get("file_size", 0)),
    )


class _NativeGeneralTextMetrics:
    """Strict Skia font metrics used by the renderer-neutral General prefab builder."""

    def __init__(
        self,
        measure,
        font_path: Path,
        expected_font_name: str = "FOT-RodinNTLGPro-DB",
        eb_font_path: Path | None = None,
    ) -> None:
        self._measure_batch = measure
        self.font_path = font_path
        self.expected_font_name = expected_font_name
        # Titles, tabs and tags use the EB face; without a deployed EB font they fall back to DB.
        self.eb_font_path = eb_font_path or font_path
        self._cache: dict[tuple[str, str, float], dict[str, Any]] = {}

    @classmethod
    def create(
        cls,
        font_path: Path | None,
        *,
        expected_font_name: str = "FOT-RodinNTLGPro-DB",
        eb_font_path: Path | None = None,
    ) -> _NativeGeneralTextMetrics | None:
        if font_path is None:
            return None
        try:
            resolved = font_path.resolve(strict=True)
        except OSError:
            return None
        if not resolved.is_file():
            return None
        native = load_native_renderer()
        measure = getattr(native, "measure_text_batch", None)
        capability = int(getattr(native, "TEXT_METRICS_CAPABILITY", 0) or 0)
        if capability < _REQUIRED_NATIVE_TEXT_METRICS_CAPABILITY or not callable(measure):
            return None
        resolved_eb = None
        if eb_font_path is not None:
            try:
                resolved_eb = eb_font_path.resolve(strict=True)
            except OSError:
                resolved_eb = None
        return cls(measure, resolved, expected_font_name, resolved_eb)

    def font_file(self, font: GeneralFontRef) -> Path:
        if font.name == self.expected_font_name:
            return self.font_path
        if font.name == GENERAL_FONT_EB.name:
            return self.eb_font_path
        raise ValueError(f"unsupported native General prefab font: {font.name}")

    @staticmethod
    def font_ir_name(font: GeneralFontRef) -> str:
        return _GENERAL_EB_FONT_IR_NAME if font.name == GENERAL_FONT_EB.name else _GENERAL_FONT_IR_NAME

    def measure(self, text: str, font: GeneralFontRef, size: float) -> dict[str, Any]:
        font_path = self.font_file(font)
        key = (str(font_path), str(text), float(size))
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        results = list(
            self._measure_batch(
                str(font_path.parent),
                str(font_path),
                [(key[1], key[2])],
            )
        )
        if len(results) != 1:
            raise ValueError("native text metrics returned the wrong batch length")
        metric = dict(results[0])
        bbox = tuple(float(value) for value in metric.get("pillow_bbox", ()))
        if len(bbox) != 4 or not all(math.isfinite(value) for value in bbox):
            raise ValueError("native text metrics returned an invalid Pillow-relative bbox")
        ascent = float(metric.get("ascent", math.nan))
        descent = float(metric.get("descent", math.nan))
        if not math.isfinite(ascent) or not math.isfinite(descent) or ascent < 0.0 or descent < 0.0:
            raise ValueError("native text metrics returned invalid ascent/descent values")
        metric["pillow_bbox"] = bbox
        metric["ascent"] = ascent
        metric["descent"] = descent
        self._cache[key] = metric
        return metric

    def text_bbox(
        self,
        text: str,
        font: GeneralFontRef,
        size: float,
    ) -> tuple[float, float, float, float]:
        return self.measure(text, font, size)["pillow_bbox"]

    def text_advance(self, text: str, font: GeneralFontRef, size: float) -> float:
        return float(self.measure(text, font, size)["advance"])

    def anchor_placement(
        self,
        *,
        text: str,
        pos: tuple[float, float],
        size: float,
        anchor: str | None,
        font: GeneralFontRef = GeneralFontRef(),
    ) -> tuple[str, float]:
        """Translate the Pillow ``draw.text`` anchor into IR alignment + alphabetic baseline."""

        anchor = anchor or "la"
        if len(anchor) != 2 or anchor[0] not in "lmr" or anchor[1] not in "ams":
            raise ValueError(f"unsupported native General text anchor: {anchor!r}")
        align = {"l": "left", "m": "center", "r": "right"}[anchor[0]]
        metric = self.measure(text, font, size)
        y = float(pos[1])
        if anchor[1] == "a":
            baseline = y + metric["ascent"]
        elif anchor[1] == "m":
            baseline = y + (metric["ascent"] - metric["descent"]) * 0.5
        else:
            baseline = y
        return align, baseline

    def text_placement(self, op: GeneralTextOp) -> tuple[str, float]:
        return self.anchor_placement(
            text=op.text,
            pos=op.pos,
            size=op.size,
            anchor=op.anchor,
            font=op.font,
        )


def _png_bytes_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _png_header_size(path: Path) -> tuple[int, int] | None:
    """Width/height from a PNG IHDR without decoding pixels (None for anything else)."""

    try:
        with path.open("rb") as handle:
            size = _png_bytes_size(handle.read(24))
    except OSError:
        return None
    return size if size is not None and size[0] > 0 and size[1] > 0 else None


def _existing_native_asset(path: Any) -> tuple[str, str | None]:
    """Classify an optional filesystem resource before an IR scene is mutated.

    ``outside`` is distinct from ``missing``: an explicitly supplied path that escapes the
    configured asset root must decline the whole element instead of being silently omitted.
    """

    if path is None:
        return "missing", None
    candidate = Path(path)
    asset_path = _relative_asset_path(candidate)
    if asset_path is None:
        return "outside", None
    try:
        resolved = candidate.resolve(strict=True)
    except OSError:
        return "missing", None
    if not resolved.is_file():
        return "missing", None
    return "ready", asset_path


@dataclass(frozen=True, slots=True)
class _PreparedCardDisplayList:
    display_list: CardDisplayList
    asset_paths: dict[int, str]
    text_placements: dict[int, tuple[str, float]]


def _prepare_native_card_display_list(
    display_list: CardDisplayList,
    metrics: _NativeGeneralTextMetrics | None,
) -> _PreparedCardDisplayList | None:
    """Resolve every card dependency without opening or decoding an image in Pillow."""

    asset_paths: dict[int, str] = {}
    text_placements: dict[int, tuple[str, float]] = {}
    for op in display_list.ops:
        if not _prepare_native_card_op(op, metrics, asset_paths, text_placements):
            return None
    return _PreparedCardDisplayList(display_list, asset_paths, text_placements)


def _emit_prepared_card_ops(scene: _SceneAssembler, prepared: _PreparedCardDisplayList) -> None:
    """Replay one natural-size card display list into the current isolated surface."""

    for op in prepared.display_list.ops:
        if isinstance(op, CardCoverArtOp):
            _emit_prepared_card_cover_art(scene, prepared, op)
            continue
        if isinstance(op, CardRectOp):
            _emit_prepared_card_rect(scene, op)
            continue
        if isinstance(op, CardTextOp):
            _emit_prepared_card_text(scene, prepared, op)
            continue
        if not isinstance(op, CardSpriteOp):
            raise TypeError(f"unsupported native card display-list op: {type(op).__name__}")
        _emit_prepared_card_sprite(scene, prepared, op)


def _emit_native_card_general(renderer: PNGRenderer, content: Any, scene: _SceneAssembler) -> str | None:
    """Compose LeaderCard/Deck from their shared CardDisplayList without Pillow pixels."""

    file_name = _native_card_general_name(renderer, content)
    if file_name is None:
        return None
    metrics = _NativeGeneralTextMetrics.create(renderer.general_font_path(), eb_font_path=_general_eb_font(renderer))
    prepared_cards = (
        _prepare_native_leader_card(renderer, metrics)
        if file_name == "LeaderCard"
        else _prepare_native_deck_cards(renderer, metrics)
    )
    if prepared_cards is None:
        return None
    transform = _native_content_transform(renderer, content)
    if transform is None:
        return None
    sx, sy, angle = transform
    outer_size = GENERAL_NATIVE_SIZES[file_name]
    with scene.builder.unity_subscene(
        size=outer_size,
        anchor=renderer.unity_point(content.object_data.get("position", {})),
        object_scale=(sx, sy),
        post_scale=(renderer.position_scale_x, renderer.position_scale_y),
        rotation=angle,
    ):
        _emit_native_card_general_contents(scene, outer_size, prepared_cards)
    return "native"


def _emit_native_card_member(renderer: PNGRenderer, content: Any, scene: _SceneAssembler) -> bool:
    """Replay full/clip CardContentView from the same CardDisplayList as Pillow."""

    if content.kind != "card_member" or not content.object_data.get("visible", False):
        return False
    display_list_for = getattr(renderer, "build_card_member_display_list", None)
    font_path_for = getattr(renderer, "general_font_path", None)
    if not callable(display_list_for) or not callable(font_path_for):
        return False
    display_list = display_list_for(content.item)
    if display_list is None or display_list.render_size is not None:
        return False
    metrics = _NativeGeneralTextMetrics.create(font_path_for(), eb_font_path=_general_eb_font(renderer))
    prepared = _prepare_native_card_display_list(display_list, metrics)
    if prepared is None:
        return False

    scale = content.object_data.get("scale") or {}
    sx = float(scale.get("x") or 1.0)
    sy = float(scale.get("y") or sx or 1.0)
    if not all(math.isfinite(value) and abs(value) > 0.0 for value in (sx, sy)):
        return False
    angle = renderer.rotation_sign * unity_rotation_degrees(content.object_data.get("rotation", {}))
    with scene.builder.unity_subscene(
        size=display_list.size,
        anchor=renderer.unity_point(content.object_data.get("position", {})),
        object_scale=(sx, sy),
        post_scale=(renderer.position_scale_x, renderer.position_scale_y),
        rotation=angle,
    ):
        _emit_prepared_card_ops(scene, prepared)
    return True


def _emit_native_general(renderer: PNGRenderer, content: Any, scene: _SceneAssembler) -> str | None:
    """Replay shared GeneralContentView prefabs without a Pillow pixel surface.

    ``"native"`` means a subscene was appended, ``"noop"`` preserves a prefab's historical
    legal no-render result, and ``None`` declines to the compatibility renderer.
    """

    if content.kind != "general" or not content.object_data.get("visible", False):
        return None
    resource_for = getattr(renderer, "image_resource_for", None)
    font_path_for = getattr(renderer, "general_font_path", None)
    if not callable(resource_for) or not callable(font_path_for):
        return None
    resource = resource_for("general", content.item)
    file_name = str(resource.get("fileName", "") or "")
    if file_name not in _NATIVE_GENERAL_PREFABS:
        return None
    metrics = _NativeGeneralTextMetrics.create(font_path_for(), eb_font_path=_general_eb_font(renderer))
    if metrics is None:
        return None

    display_list = _build_native_general_display_list(renderer, file_name, metrics)
    if display_list is None:
        return "noop"
    prepared = _prepare_native_general_display_list(renderer, metrics, display_list)
    if prepared is None:
        return None
    transform = _native_content_transform(renderer, content)
    if transform is None:
        return None
    sx, sy, angle = transform
    surface_size, inset = _centered_surface(display_list.size)
    with scene.builder.unity_subscene(
        size=surface_size,
        anchor=renderer.unity_point(content.object_data.get("position", {})),
        object_scale=(sx, sy),
        post_scale=(renderer.position_scale_x, renderer.position_scale_y),
        rotation=angle,
    ):
        if inset == (0.0, 0.0):
            _emit_native_general_ops(scene, prepared, display_list.ops)
        else:
            with scene.builder.group(offset=inset):
                _emit_native_general_ops(scene, prepared, display_list.ops)
    return "native"


def _centered_surface(size: tuple[float, float]) -> tuple[tuple[int, int], tuple[float, float]]:
    """Whole-pixel subscene for a fractional prefab rect (e.g. 638x190.5), same centre.

    The subscene is anchored at its centre (pivot 0.5), so a fractional prefab is drawn inset
    into the next even-sized surface instead of being cut to an integer size.
    """

    width, height = (float(value) for value in size)
    if width.is_integer() and height.is_integer():
        return (int(width), int(height)), (0.0, 0.0)
    padded = (2 * math.ceil(width / 2.0), 2 * math.ceil(height / 2.0))
    return padded, ((padded[0] - width) / 2.0, (padded[1] - height) / 2.0)


def _native_honor_sources(
    renderer: PNGRenderer,
    request: HonorRequest,
) -> tuple[str, dict[str, ImageSource | None] | None]:
    """Resolve one honor branch to lazy, root-confined image refs.

    The backend-neutral manifest owns branch selection and required/optional semantics.
    ``unrenderable`` may try a lower-priority request key; ``hybrid`` preserves the selected
    request's precedence and declines the whole element.
    """

    def source_factory(path):
        asset_path = _relative_asset_path(path)
        if asset_path is None:
            raise ValueError(f"honor asset is outside ASSETS_BASE_DIR: {path}")
        return _header_only_asset_ref(path, asset_path)

    try:
        resolution = resolve_honor_assets(
            request,
            path_resolver=renderer.resolve_request_asset_path,
            source_factory=source_factory,
        )
    except _NativeAssetInfoUnavailable:
        return "hybrid", None
    return resolution.status, None if resolution.sources is None else dict(resolution.sources)


def _native_honor_candidates(
    renderer: PNGRenderer,
    content: Any,
) -> Iterator[HonorRequest | dict[str, Any] | None] | None:
    """Honor requests in Pillow precedence order, with masterdata derivation last."""

    full_size = bool_from_profile(content.item.get("fullSize", False))
    if content.kind == "honor":
        honor_id = content_data_id("honor", content.item)
        level = renderer.user_honor_level_for(honor_id)
        keys = (renderer.honor_slot_key(honor_id, level, full_size), str(honor_id))
        customization = honor_customization_from(content.item)

        def ordinary_candidates():
            build_request = getattr(renderer, "build_masterdata_honor_request", None)
            if customization:
                # Same order as PNGRenderer.compose_honor_image for a customized slot.
                yield renderer.honor_requests.get(
                    renderer.custom_honor_slot_key(honor_id, level, full_size, customization)
                )
                yield (
                    build_request(honor_id, level, full_size, customization=customization)
                    if callable(build_request)
                    else None
                )
            yield from (renderer.honor_requests.get(key) for key in keys)
            yield build_request(honor_id, level, full_size) if callable(build_request) else None

        return ordinary_candidates()
    if content.kind != "bonds_honor":
        return None

    honor_id = content_data_id("bonds_honor", content.item)
    level = renderer.user_bonds_honor_level_for(honor_id)
    word_id = int(content.item.get("wordId", 0) or 0)
    inverse = bool_from_profile(content.item.get("inverse", False))
    use_unit_virtual_singer = bool_from_profile(content.item.get("useUnitVirtualSinger", False))
    keys = [
        renderer.bonds_honor_slot_key(
            honor_id,
            level,
            full_size,
            word_id,
            inverse,
            use_unit_virtual_singer,
        )
    ]
    if use_unit_virtual_singer:
        keys.append(renderer.bonds_honor_slot_key(honor_id, level, full_size, word_id, inverse))
    keys.append(str(honor_id))

    def bonds_candidates():
        yield from (renderer.bonds_honor_requests.get(key) for key in keys)
        build_request = getattr(renderer, "build_masterdata_bonds_honor_request", None)
        yield build_request(content.item, full_size) if callable(build_request) else None

    return bonds_candidates()


def _emit_native_honor(renderer: PNGRenderer, content: Any, scene: _SceneAssembler) -> bool:
    """Lower normal, birthday, bonds, and empty badges through ``HonorBadgeBox``.

    The tree first renders at the badge's natural size inside ``UnitySubscene``. Rust then
    applies the same two sequential Unity scale stages and center-pivot placement as the Pillow
    custom-profile path. Bonds full-resize/destination-clip operations stay asset-backed.
    """

    if not content.object_data.get("visible", False):
        return False
    candidates = _native_honor_candidates(renderer, content)
    if candidates is None:
        return False

    seen_candidates: set[int] = set()

    for candidate in candidates:
        if candidate is None or id(candidate) in seen_candidates:
            continue
        seen_candidates.add(id(candidate))
        request = _honor_request_from_candidate(candidate)
        if request is None:
            return False
        status, badge = _lower_native_honor_request(renderer, request)
        if status == "unrenderable":
            continue
        if status != "ready" or badge is None:
            return False
        return _emit_native_honor_badge(renderer, content, scene, badge)
    return False


def _native_profile_honor_badge(
    renderer: PNGRenderer,
    row: dict[str, Any],
    *,
    full_size: bool,
) -> tuple[str, NativeSubtree | None]:
    """Resolve one HonorDeck slot with the exact Pillow request-key precedence.

    ``"ready"`` carries an entirely asset-backed badge tree. ``"missing"`` means every profile
    and ordinary-honor candidate was absent or lacked its required base. ``"hybrid"`` means a
    renderable higher-priority request needs a badge mode or supplied resource the native path
    cannot reproduce. Both non-ready states make the whole deck decline: an expected profile
    slot may never disappear behind a native-success classification.
    """

    seq = int(row.get("seq", 0) or 0)
    honor_id = int(row.get("honorId", 0) or 0)
    level = int(row.get("honorLevel", 0) or 0)
    customization = honor_customization_from(row)
    candidates = honor_deck_request_candidates(
        seq=seq,
        honor_id=honor_id,
        honor_level=level,
        full_size=full_size,
        honor_background_id=customization.background_id,
        honor_word_id=customization.word_id,
    )
    for payload in _native_profile_honor_payloads(renderer, candidates):
        request = HonorRequest.model_validate(payload)
        status, badge = _lower_native_honor_request(renderer, request)
        if status in {"unrenderable", "missing"}:
            continue
        if status != "ready" or badge is None:
            return "hybrid", None
        return "ready", badge
    return "missing", None


def _emit_native_honor_deck(renderer: PNGRenderer, content: Any, scene: _SceneAssembler) -> str | None:
    """Compose the profile HonorDeck prefab without a Pillow surface.

    Slot requests are resolved before the scene is mutated. Every row in ``userProfileHonors``
    is an expected slot: a missing, unsupported, or corrupt slot declines the whole element so
    scene-completeness telemetry cannot call a partial deck native.
    """

    if content.kind != "general" or not content.object_data.get("visible", False):
        return None
    resource_for = getattr(renderer, "image_resource_for", None)
    if not callable(resource_for):
        return None
    resource = resource_for("general", content.item)
    if str(resource.get("fileName", "") or "") != "HonorDeck":
        return None
    plan = build_honor_deck_plan(renderer.profile_context.get("userProfileHonors", []) or [])
    if plan is None:
        return None

    slots: list[tuple[NativeSubtree, tuple[int, int, int, int], int]] = []
    for slot in plan.slots:
        status, badge = _native_profile_honor_badge(
            renderer,
            dict(slot.profile_row),
            full_size=slot.full_size,
        )
        if status != "ready":
            return None
        assert badge is not None
        slots.append(
            (
                badge,
                (
                    *slot.target_xy,
                    *slot.target_size,
                ),
                slot.index,
            )
        )

    assert plan.panel is not None
    background_path = renderer.unity_ui_sprite_path(plan.panel.sprite_name)
    background_asset = _relative_asset_path(background_path) if background_path is not None else None
    if background_path is not None and background_asset is None:
        return None
    placeholders: list[tuple[Any, str]] = []
    for empty in plan.empty_slots:
        resolved, ref = _resolve_native_general_sprite(
            renderer,
            GeneralSpriteOp(empty.sprite_name, empty.target_rect, resource_policy="optional"),
        )
        if not resolved:
            return None
        if ref is not None:
            placeholders.append((empty, ref))
    scale = content.object_data.get("scale") or {}
    sx = float(scale.get("x") or 1.0)
    sy = float(scale.get("y") or sx or 1.0)
    if not all(math.isfinite(value) and abs(value) > 0.0 for value in (sx, sy)):
        return None
    angle = renderer.rotation_sign * unity_rotation_degrees(content.object_data.get("rotation", {}))
    size = plan.natural_size
    scene.flush_direct_layer()
    with scene.builder.unity_subscene(
        size=size,
        anchor=renderer.unity_point(content.object_data.get("position", {})),
        object_scale=(sx, sy),
        post_scale=(renderer.position_scale_x, renderer.position_scale_y),
        rotation=angle,
    ):
        if background_asset is not None:
            scene.builder.sliced_image(
                path=background_asset,
                pos=(round(plan.panel.target_rect[0]), round(plan.panel.target_rect[1])),
                size=(
                    round(plan.panel.target_rect[2] - plan.panel.target_rect[0]),
                    round(plan.panel.target_rect[3] - plan.panel.target_rect[1]),
                ),
                border=plan.panel.sliced_border,
                tint=image_tint(unity_tint_rgba(plan.panel.tint), "recolor"),
            )
        for empty, ref in placeholders:
            if ref.startswith(_EMBEDDED_GENERAL_SPRITE):
                ref = scene.embedded_sprite_ref(ref.removeprefix(_EMBEDDED_GENERAL_SPRITE))
            left, top, right, bottom = empty.target_rect
            scene.builder.sliced_image(
                path=ref,
                pos=(left, top),
                size=(right - left, bottom - top),
                border=empty.sliced_border,
                tint=image_tint(unity_tint_rgba(empty.tint), "recolor"),
            )
        for badge, (left, top, width, height), slot_index in slots:
            with scene.builder.unity_subscene(
                size=badge.size,
                anchor=(left + width / 2.0, top + height / 2.0),
                # Keep paste_in_rect's compose-then-Lanczos resize separate from the outer
                # panel's Unity scaling/rotation. The subtree retains lazy asset references;
                # only Rust reads back and resizes the completed badge surface.
                object_scale=(width / badge.size[0], height / badge.size[1]),
                post_scale=(1.0, 1.0),
                rotation=0.0,
                sampling="pillow_lanczos" if badge.size != (width, height) else "catmull_rom",
            ):
                badge.splice_into(
                    scene.builder,
                    scene.mem_images,
                    namespace=f"custom.honor.deck.{slot_index}",
                    require_asset_backed=True,
                )
    return "native"


def _emit_native_asset_image(renderer: PNGRenderer, content: Any, scene: _SceneAssembler) -> bool:
    """Lower intrinsic-size ImageContentView assets without opening them in Pillow."""

    if not content.object_data.get("visible", False):
        return False
    path = None
    if content.kind in STATIC_IMAGE_CONTENT_KINDS:
        resource = renderer.image_resource_for(content.kind, content.item)
        path = renderer.resource_path(resource)
    elif content.kind == "stamp":
        stamp_id = int(content.item.get("id", content.item.get("stampId", 0)) or 0)
        stamp_asset = renderer.stamp_assets.get(stamp_id, {})
        image_path = str(stamp_asset.get("imagePath", stamp_asset.get("image_path", "")) or "").strip()
        if image_path:
            path = renderer.resolve_request_asset_path(image_path)
        if path is None:
            path = renderer.stamp_resource_path(renderer.image_resource_for("stamp", content.item))
    else:
        return False
    if path is None or (asset_path := _relative_asset_path(path)) is None:
        return False

    scale = content.object_data.get("scale") or {}
    sx = float(scale.get("x", 1.0))
    sy = float(scale.get("y", sx))
    if not all(math.isfinite(value) and abs(value) > 0.0 for value in (sx, sy)):
        return False
    angle = renderer.rotation_sign * unity_rotation_degrees(content.object_data.get("rotation", {}))
    if content.kind == "collection" and _is_can_badge(renderer, content):
        return _emit_native_can_badge(renderer, content, scene, path, asset_path, (sx, sy), angle)
    tint, alpha = None, 1.0
    if content.kind == "user_interface_icon":
        color, alpha = renderer.user_interface_icon_tint(content.item)
        tint = image_tint(color, "multiply")
    scene.builder.unity_image(
        path=asset_path,
        anchor=renderer.unity_point(content.object_data.get("position", {})),
        object_scale=(sx, sy),
        post_scale=(renderer.position_scale_x, renderer.position_scale_y),
        rotation=angle,
        alpha=alpha,
        tint=tint,
    )
    return True


def _is_can_badge(renderer: PNGRenderer, content: Any) -> bool:
    resource = renderer.image_resource_for("collection", content.item)
    return str(resource.get("customProfileResourceCollectionType", "") or "") == "can_badge"


def _emit_native_can_badge(
    renderer: PNGRenderer,
    content: Any,
    scene: _SceneAssembler,
    path: Path,
    asset_path: str,
    object_scale: tuple[float, float],
    angle: float,
) -> bool:
    """Can badge with its ``Sekai/Sprites/Badge`` material at rest (see badge_lighting).

    Inside the natural-size subscene: an opaque black plate, the badge times 0.96, the resting
    specular added with ``plus``, then the badge's own alpha masks the group. Straight RGB is
    ``0.96 * rgb + specular`` wherever the badge is opaque (its anti-aliased rim is slightly
    darker than the shader's, by ``0.96 * rgb * (1 - alpha)``).
    """

    size = _png_header_size(path)
    if size is None:
        return False
    key = "embedded.badge.specular_rest"
    if key not in scene.mem_images:
        scene.mem_images[key] = badge_specular_png()
    diffuse = round(255 * BADGE_DIFFUSE_SCALE)
    with scene.builder.unity_subscene(
        size=size,
        anchor=renderer.unity_point(content.object_data.get("position", {})),
        object_scale=object_scale,
        post_scale=(renderer.position_scale_x, renderer.position_scale_y),
        rotation=angle,
    ):
        with scene.builder.group(size=size, mask=asset_path):
            scene.builder.rect((0, 0), size, fill=(0, 0, 0, 255))
            scene.builder.image(
                asset_path,
                (0, 0),
                size,
                sampling="linear",
                tint=image_tint((diffuse, diffuse, diffuse, 255), "multiply"),
            )
            scene.builder.image(f"mem:{key}", (0, 0), size, sampling="linear", blend="plus")
    return True


def _emit_native_shape(renderer: PNGRenderer, content: Any, scene: _SceneAssembler) -> bool:
    """Lower the production SDF-shape configuration directly to an asset-backed Rust node."""

    if (
        content.kind != "shape"
        or not content.object_data.get("visible", False)
        or renderer.shape_outline_mode != "sdf"
        or not renderer.shape_sdf_screen_fwidth
    ):
        return False
    resource = renderer.shapes.get(int(content.item.get("id", 0)), {})
    path = renderer.shape_resource_path(resource)
    if path is None:
        return False
    resource_file = str(resource.get("fileName", "")).strip().lower()
    if resource_file == "triangle" and renderer.triangle_mode != "asset":
        return False
    asset_path = _relative_asset_path(path)
    if asset_path is None:
        return False

    scale = content.object_data.get("scale") or {}
    sx = float(scale.get("x", 1.0))
    sy = float(scale.get("y", sx))
    if not all(math.isfinite(value) and abs(value) > 0.0 for value in (sx, sy)):
        return False
    outline_size = max(0.0, min(1.0, float(content.item.get("outlineSize", 0.0) or 0.0)))
    outer_fill_ratio = max(
        0.0,
        min(
            1.0,
            outline_size
            * SHAPE_NATIVE_OUTLINE_FILL_RATIO_FACTOR
            * renderer.shape_sdf_ratio_scale
            * renderer.shape_sdf_outer_factor,
        ),
    )
    face_dilate = max(
        -1.0,
        min(1.0, outline_size * renderer.shape_sdf_ratio_scale * renderer.shape_sdf_face_factor),
    )
    fill_color = renderer.master_color(content.item.get("colorId"))
    outline_color = renderer.master_color(content.item.get("outlineColorId"))
    angle = renderer.rotation_sign * unity_rotation_degrees(content.object_data.get("rotation", {}))
    scene.builder.sdf_shape(
        path=asset_path,
        anchor=renderer.unity_point(content.object_data.get("position", {})),
        sdf_scale=(sx, sy),
        post_scale=(renderer.position_scale_x, renderer.position_scale_y),
        rotation=angle,
        field_channel="alpha" if renderer.shape_sdf_source == "alpha" else "red",
        fill_color=hex_to_rgba(fill_color, 1.0)[:3],
        fill_alpha=data_alpha(content.item, "alpha"),
        outline_color=hex_to_rgba(outline_color, 1.0)[:3],
        outline_alpha=data_alpha(content.item, "outlineAlpha"),
        outer_fill_ratio=outer_fill_ratio,
        face_dilate=face_dilate,
        softness=max(0.0, renderer.shape_sdf_softness),
    )
    return True


_CARD_VIEW_GRAPHIC = "card_view.graphic"
_CARD_VIEW_STENCIL = "card_view.stencil"
CARD_VIEW_MEM_KEYS = frozenset({_CARD_VIEW_GRAPHIC, _CARD_VIEW_STENCIL})


def element_mem_images(mem_images: dict[str, Any]) -> dict[str, Any]:
    """``mem_images`` without the constant ProfileCardView mask frame (see card_view_mask)."""

    return {key: value for key, value in mem_images.items() if key not in CARD_VIEW_MEM_KEYS}


def _build_scene(
    renderer: PNGRenderer,
    card: dict[str, Any],
) -> tuple[bytes, dict[str, tuple], CustomProfileSceneReport]:
    canvas_size = (int(PROFILE_RENDER_VIEW_W), int(PROFILE_RENDER_VIEW_H))
    general_font_path_for = getattr(renderer, "general_font_path", None)
    general_font_path = general_font_path_for() if callable(general_font_path_for) else None
    general_eb_font_path_for = getattr(renderer, "general_eb_font_path", None)
    general_eb_font_path = general_eb_font_path_for() if callable(general_eb_font_path_for) else None
    builder = _new_builder(
        *canvas_size,
        general_font_path=general_font_path,
        general_eb_font_path=general_eb_font_path,
    )
    # ProfileCardView (see card_view_mask): the white sliced-r20 mask graphic is the base every
    # element is drawn on, and the whole card, base included, is clipped by its hard stencil —
    # the same order as render_card (graphic, elements, then the stencil multiply).
    scene = _SceneAssembler(builder, canvas_size, sys.maxsize)
    card_view_scale_for = getattr(renderer, "card_view_scale", None)
    card_view_scale = (
        card_view_scale_for()
        if callable(card_view_scale_for)
        else (canvas_size[0] / PROFILE_CARD_VIEW_W, canvas_size[1] / PROFILE_CARD_VIEW_H)
    )
    graphic_png, stencil_png = card_view_mask_pngs(canvas_size, card_view_scale)
    scene.mem_images[_CARD_VIEW_GRAPHIC] = graphic_png
    scene.mem_images[_CARD_VIEW_STENCIL] = stencil_png
    builder.push_group((0, 0), canvas_size, mask=f"mem:{_CARD_VIEW_STENCIL}")
    builder.image(f"mem:{_CARD_VIEW_GRAPHIC}", (0, 0), canvas_size, sampling="nearest")
    card_ref = renderer.native_card_ref(card)
    contents = renderer.build_native_contents(card)
    report = CustomProfileSceneReport(elements_total=len(contents))

    # Same walk as render_card's direct-raster loop: decorative TMP texts become native SdfQuads
    # (Phase 2 — Python keeps layout + the PIL field warp, the node shades per pixel); if the
    # element is not quad-eligible the accumulating full-canvas direct layer takes it, and
    # everything else renders to a local layer placed by the shared layer_transform_inputs
    # numbers. Audit records mirror the Pillow statuses.
    for content in contents:
        if _is_empty_text_noop(renderer, content):
            _record_native_content_result(renderer, card_ref, content, report, ("rendered-native", "noop"))
            continue
        if _emit_native_omikuji_collection(renderer, content, scene):
            _record_native_content_result(renderer, card_ref, content, report, ("rendered-native", "native"))
            continue
        if _emit_native_asset_image(renderer, content, scene):
            renderer.record_native_audit(card_ref, content, "rendered-native", None)
            report.observe(content, "native")
            continue
        if _emit_native_shape(renderer, content, scene):
            renderer.record_native_audit(card_ref, content, "rendered-native", None)
            report.observe(content, "native")
            continue
        if _emit_native_card_member(renderer, content, scene):
            renderer.record_native_audit(card_ref, content, "rendered-native", None)
            report.observe(content, "native")
            continue
        card_general_result = _emit_native_card_general(renderer, content, scene)
        if card_general_result == "native":
            renderer.record_native_audit(card_ref, content, "rendered-native", None)
            report.observe(content, "native")
            continue
        honor_deck_result = _emit_native_honor_deck(renderer, content, scene)
        if honor_deck_result == "native":
            renderer.record_native_audit(card_ref, content, "rendered-native", None)
            report.observe(content, "native")
            continue
        if honor_deck_result == "noop":
            renderer.record_native_audit(card_ref, content, "rendered-native", None)
            report.observe(content, "noop")
            continue
        general_result = _emit_native_general(renderer, content, scene)
        if general_result == "native":
            renderer.record_native_audit(card_ref, content, "rendered-native", None)
            report.observe(content, "native")
            continue
        if general_result == "noop":
            renderer.record_native_audit(card_ref, content, "rendered-native", None)
            report.observe(content, "noop")
            continue
        if _emit_native_honor(renderer, content, scene):
            renderer.record_native_audit(card_ref, content, "rendered-native", None)
            report.observe(content, "native")
            continue
        if _emit_native_simple_tmp_text(renderer, content, scene):
            renderer.record_native_audit(card_ref, content, "rendered-native", None)
            report.observe(content, "native")
            continue
        quads = _direct_text_quads(renderer, content, scene.max_mem_bytes - scene.mem_bytes)
        if quads is not None:
            renderer.record_native_audit(card_ref, content, "rendered-direct", None)
            if quads:
                if not scene.emit_sdf_quads(quads):
                    raise ValueError("native text requires neutral glyph fields")
                report.observe(content, "native")
            else:
                report.observe(content, "noop")
            continue
        # Match Pillow's direct-decoration attempt before its local text fallback.
        # A missing static glyph declines the whole direct field sequence.
        try:
            emitted_text = _emit_native_sdf_tmp_text(renderer, content, scene, direct_declined=True)
        except ValueError:
            if content.kind != "text":
                raise
            deferred = _deferred_text_quads(renderer, content, scene.max_mem_bytes - scene.mem_bytes)
            if deferred is None or not scene.emit_sdf_quads(deferred):
                raise
            emitted_text = True
        if emitted_text:
            renderer.record_native_audit(card_ref, content, "rendered-native", None)
            report.observe(content, "native")
            continue
        # Native service rendering never materializes a Pillow layer. Hidden objects need
        # no pixels; an unsupported visible element makes the whole scene incomplete.
        status = "unresolved" if content.object_data.get("visible", False) else "hidden"
        renderer.record_native_audit(card_ref, content, status, None)
        report.observe(content, status)
    scene.flush_direct_layer()
    builder.pop_group()
    # The two constant card-view frame PNGs are not element rasters.
    report.mem_images = len(element_mem_images(scene.mem_images))
    report.mem_bytes = scene.mem_bytes

    ir_json = json.dumps(builder.build(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return ir_json, scene.mem_images, report


async def try_render_custom_profile_card_payload(
    request: CustomProfileCardRenderRequest,
    *,
    raise_errors: bool = False,
) -> EncodedImagePayload | None:
    attempt = await try_render_custom_profile_card_attempt(request)
    if raise_errors and attempt.error is not None:
        if isinstance(attempt.error, ValueError):
            attempt.reject()
        else:
            attempt.record(500)
        raise attempt.error
    attempt.record()
    return attempt.payload


async def try_render_custom_profile_card_attempt(
    request: CustomProfileCardRenderRequest,
) -> CustomProfileSkiaAttempt:
    """Build a deferred Skia attempt for the Custom Profile route."""
    if not skia_plot_enabled():
        return CustomProfileSkiaAttempt(None, OUTCOME_DISABLED)
    try:
        native = load_native_renderer()
    except ImportError as exc:
        # Also where any wheel older than REQUIRED_NATIVE_IR_CAPABILITY fails open.
        logger.error("haruki_skia_renderer not importable; falling back to Pillow error_type=ImportError")
        return CustomProfileSkiaAttempt(
            None,
            OUTCOME_FALLBACK,
            error_stage="renderer_load",
            error_type="ImportError",
            exception_diagnostic=capture_safe_exception(exc),
            error=exc.__cause__ or exc,
        )

    started = time.perf_counter()
    try:
        result, report = await run_in_pool(
            _render_custom_profile_native_scene,
            native,
            dict(request.card),
            dict(request.profile_context),
            dict(request.resources),
            request.region,
        )
    except _CustomProfileSkiaStageError as exc:
        # FAIL-OPEN (honor doctrine): anything escaping here would skip _record and 500 instead
        # of letting Pillow render and raise the canonical error (e.g. the ValueError -> 400).
        cause = exc.__cause__ or exc
        if exc.stage == "native_render":
            _classify_native_render_error(cause)
        return CustomProfileSkiaAttempt(
            None,
            OUTCOME_ERROR,
            report=exc.report,
            error_stage=exc.stage,
            error_type=type(cause).__name__,
            exception_diagnostic=capture_safe_exception(exc),
            error=exc.__cause__ or exc,
        )
    except Exception as exc:
        return CustomProfileSkiaAttempt(
            None,
            OUTCOME_ERROR,
            error_stage="pool_dispatch",
            error_type=type(exc).__name__,
            exception_diagnostic=capture_safe_exception(exc),
            error=exc.__cause__ or exc,
        )
    scene_metrics = report.metrics()
    if result is None:
        from src.core.debug import current_request_context

        context = current_request_context()
        logger.warning(
            "custom_profile.scene id=%s complete=false visible=%d native=%d hybrid=%d "
            "missing=%d unresolved=%d mem_images=%d mem_bytes=%d issues_by_kind=%s region=%s issues=%s",
            context["request_id"],
            report.visible_elements,
            report.native_elements,
            report.hybrid_elements,
            report.missing_elements,
            report.unresolved_elements,
            report.mem_images,
            report.mem_bytes,
            scene_metrics["issues_by_kind"],
            request.region,
            report.issues,
        )
        return CustomProfileSkiaAttempt(None, OUTCOME_FALLBACK, report=report)
    try:
        payload = payload_from_native(result)
    except Exception as exc:
        return CustomProfileSkiaAttempt(
            None,
            OUTCOME_ERROR,
            report=report,
            error_stage="payload_decode",
            error_type=type(exc).__name__,
            exception_diagnostic=capture_safe_exception(exc),
            error=exc.__cause__ or exc,
        )
    payload.native_metrics = {**(payload.native_metrics or {}), **report.native_metrics()}
    logger.info(
        "custom_profile_card backend=skia total=%.3fs bytes=%d image=%sx%s",
        time.perf_counter() - started,
        len(payload.image_bytes),
        payload.image_width,
        payload.image_height,
    )
    return CustomProfileSkiaAttempt(payload, OUTCOME_SKIA, report=report)


def _render_custom_profile_native_scene(
    native: Any,
    card: dict[str, Any],
    profile_context: dict[str, Any],
    resources: dict[str, Any],
    region: str,
):
    """Construct and rasterize one native scene inside the render-pool task."""

    from src.sekai.profile.custom_profile import resource_paths as _drawer
    from src.settings import (
        CUSTOM_PROFILE_ASSETS_DIR,
        CUSTOM_PROFILE_FONTS_DIR,
        CUSTOM_PROFILE_PARALLEL_WORKERS,
        CUSTOM_PROFILE_SHAPE_SPRITE_DIR,
        CUSTOM_PROFILE_TMP_FONT_METADATA,
        CUSTOM_PROFILE_UNITY_UI_SPRITE_DIR,
    )

    try:
        renderer = PNGRenderer(
            masterdata=None,
            assets=_drawer._require_region_path("custom_profile_assets_dir", CUSTOM_PROFILE_ASSETS_DIR, region),
            fonts=_drawer._require_region_path("custom_profile_fonts_dir", CUSTOM_PROFILE_FONTS_DIR, region),
            resources=resources,
            tmp_font_metadata=_drawer._optional_region_file(
                "custom_profile_tmp_font_metadata", CUSTOM_PROFILE_TMP_FONT_METADATA, region
            ),
            shape_sprite_dir=_drawer._require_region_path(
                "custom_profile_shape_sprite_dir", CUSTOM_PROFILE_SHAPE_SPRITE_DIR, region
            ),
            profile_context=profile_context,
            parallel_workers=max(1, int(CUSTOM_PROFILE_PARALLEL_WORKERS or 1)),
            parallel_stage="transform",
            clip_canvas_transform=True,
            canvas_w=int(PROFILE_RENDER_VIEW_W),
            canvas_h=int(PROFILE_RENDER_VIEW_H),
            origin_x=PROFILE_RENDER_VIEW_W / 2.0,
            origin_y=PROFILE_RENDER_VIEW_H / 2.0,
            unity_ui_sprite_dir=_drawer._require_region_path(
                "custom_profile_unity_ui_sprite_dir", CUSTOM_PROFILE_UNITY_UI_SPRITE_DIR, region
            ),
            region=region,
            max_layer_pixels=sys.maxsize,
            max_scene_bytes=sys.maxsize,
        )
    except Exception as exc:
        raise _CustomProfileSkiaStageError("renderer_init") from exc
    try:
        ir_json, mem_images, report = _build_scene(renderer, card)
    except Exception as exc:
        raise _CustomProfileSkiaStageError("scene_build") from exc
    if not report.complete:
        return None, report
    try:
        return native.render_scene(ir_json, mem_images), report
    except Exception as exc:
        raise _CustomProfileSkiaStageError("native_render", report=report) from exc


def _record_native_content_result(
    renderer: PNGRenderer,
    card_ref: dict[str, Any],
    content: Any,
    report: CustomProfileSceneReport,
    result: tuple[str, str] | None,
) -> None:
    audit_result, classification = result or ("unresolved", "unresolved")
    renderer.record_native_audit(card_ref, content, audit_result, None)
    report.observe(content, classification)


def _native_content_result(
    renderer: PNGRenderer,
    content: Any,
    scene: _SceneAssembler,
) -> tuple[str, str] | None:
    if not content.object_data.get("visible", False):
        return "hidden", "hidden"

    native_emitters = (
        _emit_native_asset_image,
        _emit_native_omikuji_collection,
        _emit_native_shape,
        _emit_native_card_member,
    )
    if any(emitter(renderer, content, scene) for emitter in native_emitters):
        return "rendered-native", "native"

    if _emit_native_card_general(renderer, content, scene) == "native":
        return "rendered-native", "native"

    for result in (
        _emit_native_honor_deck(renderer, content, scene),
        _emit_native_general(renderer, content, scene),
    ):
        if result in {"native", "noop"}:
            return "rendered-native", result

    if _emit_native_honor(renderer, content, scene):
        return "rendered-native", "native"
    if _is_empty_text_noop(renderer, content):
        return "rendered-native", "noop"
    if _emit_native_simple_tmp_text(renderer, content, scene):
        return "rendered-native", "native"

    quads = _direct_text_quads(renderer, content, scene.max_mem_bytes - scene.mem_bytes)
    if quads is None:
        return None
    if not quads:
        return "rendered-direct", "noop"
    if scene.emit_sdf_quads(quads):
        return "rendered-direct", "native"
    return None


def _emit_native_omikuji_collection(renderer: PNGRenderer, content: Any, scene: _SceneAssembler) -> bool:
    """Replay the shared omikuji result-card display list without a Pillow surface."""

    prepared = _prepare_native_omikuji(renderer, content)
    if prepared is None:
        return False
    transform = _native_content_transform(renderer, content)
    if transform is None:
        return False
    sx, sy, angle = transform

    scene.builder.register_extra_font(_omikuji_font_ir_name(prepared.font_path), prepared.font_path)
    with scene.builder.unity_subscene(
        size=prepared.display_list.size,
        anchor=renderer.unity_point(content.object_data.get("position", {})),
        object_scale=(sx, sy),
        post_scale=(renderer.position_scale_x, renderer.position_scale_y),
        rotation=angle,
    ):
        _emit_native_omikuji_ops(scene, prepared)
    return True


def _emit_native_omikuji_ops(scene: _SceneAssembler, prepared: _PreparedNativeOmikuji) -> None:
    for op in prepared.display_list.ops:
        if isinstance(op, OmikujiAssetOp):
            left, top, right, bottom = op.rect
            scene.builder.image(
                prepared.asset_paths[id(op)],
                (round(left), round(top)),
                (max(1, round(right - left)), max(1, round(bottom - top))),
                sampling={
                    "nearest": "nearest",
                    "bilinear": "linear",
                    "bicubic": "catmull_rom",
                    "lanczos": "pillow_lanczos",
                }[op.sampling],
                blend=op.blend,
            )
        elif isinstance(op, OmikujiRectOp):
            left, top, right, bottom = op.rect
            scene.builder.rect((left, top), (right - left, bottom - top), fill=op.fill)
        else:
            _emit_native_omikuji_text(
                scene, op, prepared.text_placements[id(op)], _omikuji_font_ir_name(prepared.font_path)
            )


def _omikuji_font_ir_name(font_path: Path) -> str:
    """One name per font: the slips of a card can need different ones."""
    return f"{_OMIKUJI_FONT_IR_NAME}:{font_path}"


def _emit_native_omikuji_text(
    scene: _SceneAssembler,
    op: OmikujiTextOp,
    placement: tuple[str, float],
    font_name: str,
) -> None:
    align, baseline = placement
    text_args = (
        op.text,
        "default",
        op.size,
    )
    text_kwargs = {
        "align": align,
        "baseline": "alphabetic",
        "fill": op.fill,
        "font_name": font_name,
    }
    if abs(op.rotation) < 1.0e-6:
        scene.builder.text(text_args[0], (op.pos[0], baseline), *text_args[1:], **text_kwargs)
        return
    theta = math.radians(op.rotation)
    with scene.builder.transform(
        (
            math.cos(theta),
            -math.sin(theta),
            op.pos[0],
            math.sin(theta),
            math.cos(theta),
            op.pos[1],
        )
    ):
        scene.builder.text(text_args[0], (0.0, baseline), *text_args[1:], **text_kwargs)


def _prepare_native_omikuji_ops(
    ops: list[Any],
    metrics: _NativeGeneralTextMetrics,
) -> tuple[dict[int, str], dict[int, tuple[str, float]]] | None:
    asset_paths: dict[int, str] = {}
    text_placements: dict[int, tuple[str, float]] = {}
    font_ref = GeneralFontRef(name="omikuji")
    for op in ops:
        if isinstance(op, OmikujiAssetOp):
            asset_path = _relative_asset_path(Path(op.path))
            if asset_path is None:
                return None
            asset_paths[id(op)] = asset_path
        elif isinstance(op, OmikujiTextOp):
            if op.decorative:
                return None
            text_placements[id(op)] = metrics.anchor_placement(
                text=op.text,
                pos=op.pos if abs(op.rotation) < 1.0e-6 else (0.0, 0.0),
                size=op.size,
                anchor=op.anchor,
                font=font_ref,
            )
    return asset_paths, text_placements


def _prepare_native_omikuji(renderer: PNGRenderer, content: Any) -> _PreparedNativeOmikuji | None:
    if content.kind != "collection" or not content.object_data.get("visible", False):
        return None
    resource = renderer.image_resource_for("collection", content.item)
    if str(resource.get("customProfileResourceCollectionType", "none") or "none") != "omikuji":
        return None
    target_id = int(content.item.get("targetId", 0) or 0)
    omikuji = renderer.omikujis.get(target_id)
    if not isinstance(omikuji, dict):
        return None
    background_path = renderer.omikuji_background_asset_path(omikuji)
    fortune_path = renderer.omikuji_asset_path(omikuji, "fortune")
    if background_path is None or fortune_path is None:
        return None
    background_asset = _relative_asset_path(background_path)
    fortune_asset = _relative_asset_path(fortune_path)
    if background_asset is None or fortune_asset is None:
        return None
    background_info = _native_asset_info(background_asset)
    fortune_info = _native_asset_info(fortune_asset)
    if background_info is None or fortune_info is None:
        return None
    font_path = renderer.omikuji_font_path(decorative=False, text=omikuji_text(omikuji))
    metrics = _NativeGeneralTextMetrics.create(font_path, expected_font_name="omikuji")
    if metrics is None or font_path is None:
        return None

    display_list = build_omikuji_display_list(
        omikuji,
        background_path=background_path,
        background_size=(int(background_info["width"]), int(background_info["height"])),
        fortune_path=fortune_path,
        fortune_size=(int(fortune_info["width"]), int(fortune_info["height"])),
    )
    prepared_ops = _prepare_native_omikuji_ops(display_list.ops, metrics)
    if prepared_ops is None:
        return None
    asset_paths, text_placements = prepared_ops
    return _PreparedNativeOmikuji(display_list, font_path, asset_paths, text_placements)


@dataclass(frozen=True)
class _PreparedNativeOmikuji:
    display_list: Any
    font_path: Path
    asset_paths: dict[int, str]
    text_placements: dict[int, tuple[str, float]]


def _emit_native_honor_deck_contents(
    scene: _SceneAssembler,
    plan: Any,
    slots: list[tuple[NativeSubtree, tuple[int, int, int, int], int]],
    background_asset: str | None,
) -> None:
    if background_asset is not None:
        scene.builder.sliced_image(
            path=background_asset,
            pos=(round(plan.panel.target_rect[0]), round(plan.panel.target_rect[1])),
            size=(
                round(plan.panel.target_rect[2] - plan.panel.target_rect[0]),
                round(plan.panel.target_rect[3] - plan.panel.target_rect[1]),
            ),
            border=plan.panel.sliced_border,
            tint=image_tint(unity_tint_rgba(plan.panel.tint), "recolor"),
        )
    for badge, (left, top, width, height), slot_index in slots:
        with scene.builder.unity_subscene(
            size=badge.size,
            anchor=(left + width / 2.0, top + height / 2.0),
            object_scale=(1.0, 1.0),
            post_scale=(1.0, 1.0),
            rotation=0.0,
        ):
            badge.splice_into(
                scene.builder,
                scene.mem_images,
                namespace=f"custom.honor.deck.{slot_index}",
                require_asset_backed=True,
            )


def _native_content_transform(renderer: PNGRenderer, content: Any) -> tuple[float, float, float] | None:
    # The scales keep their sign: UnityImage/UnitySubscene mirror a negative axis about the pivot.
    scale = content.object_data.get("scale") or {}
    sx = float(scale.get("x") or 1.0)
    sy = float(scale.get("y") or sx or 1.0)
    if not all(math.isfinite(value) and abs(value) > 0.0 for value in (sx, sy)):
        return None
    angle = renderer.rotation_sign * unity_rotation_degrees(content.object_data.get("rotation", {}))
    return sx, sy, angle


def _native_honor_deck_background(renderer: PNGRenderer, plan: Any) -> tuple[bool, str | None]:
    assert plan.panel is not None
    background_path = renderer.unity_ui_sprite_path(plan.panel.sprite_name)
    if background_path is None:
        return True, None
    background_asset = _relative_asset_path(background_path)
    return background_asset is not None, background_asset


def _prepare_native_honor_deck_slots(
    renderer: PNGRenderer,
    plan: Any,
) -> list[tuple[NativeSubtree, tuple[int, int, int, int], int]] | None:
    slots: list[tuple[NativeSubtree, tuple[int, int, int, int], int]] = []
    for slot in plan.slots:
        status, badge = _native_profile_honor_badge(
            renderer,
            dict(slot.profile_row),
            full_size=slot.full_size,
        )
        if status != "ready" or badge is None:
            return None
        # Legacy paste_in_rect uses Pillow LANCZOS when a supplied badge has the wrong natural
        # size. Native custom-profile does not claim that filter yet; decline rather than
        # silently substituting Catmull-Rom through a nested subscene.
        if badge.size != slot.target_size:
            return None
        slots.append((badge, (*slot.target_xy, *slot.target_size), slot.index))
    return slots


def _native_profile_honor_payloads(renderer: PNGRenderer, candidates: Any) -> Iterator[dict[str, Any]]:
    seen_payloads: set[int] = set()
    request_maps = (
        (renderer.profile_honor_requests, candidates.profile_keys),
        (renderer.honor_requests, candidates.ordinary_keys),
    )
    for request_map, keys in request_maps:
        for key in keys:
            payload = request_map.get(key)
            if not isinstance(payload, dict) or id(payload) in seen_payloads:
                continue
            seen_payloads.add(id(payload))
            yield payload


def _emit_native_honor_badge(
    renderer: PNGRenderer,
    content: Any,
    scene: _SceneAssembler,
    badge: NativeSubtree,
) -> bool:
    scale = content.object_data.get("scale") or {}
    sx = float(scale.get("x", 1.0))
    sy = float(scale.get("y", sx))
    if not all(math.isfinite(value) and abs(value) > 0.0 for value in (sx, sy)):
        return False
    angle = renderer.rotation_sign * unity_rotation_degrees(content.object_data.get("rotation", {}))
    with scene.builder.unity_subscene(
        size=badge.size,
        anchor=renderer.unity_point(content.object_data.get("position", {})),
        object_scale=(sx, sy),
        post_scale=(renderer.position_scale_x, renderer.position_scale_y),
        rotation=angle,
    ):
        badge.splice_into(
            scene.builder,
            scene.mem_images,
            namespace="custom.honor.content",
            require_asset_backed=True,
        )
    return True


def _honor_request_from_candidate(candidate: Any) -> HonorRequest | None:
    if isinstance(candidate, HonorRequest):
        return candidate
    if isinstance(candidate, dict):
        return HonorRequest.model_validate(candidate)
    return None


def _lower_native_honor_request(
    renderer: PNGRenderer,
    request: HonorRequest,
) -> tuple[str, NativeSubtree | None]:
    source_status, images = _native_honor_sources(renderer, request)
    if source_status == "unrenderable":
        return "unrenderable", None
    if source_status != "ready" or images is None:
        return "hybrid", None
    canvas = build_honor_badge_canvas(request, images)
    if canvas is None:
        return "missing", None
    try:
        badge = lower_canvas_subtree(canvas, require_asset_backed=True, export_format="png")
    except NativeSubtreeError:
        return "hybrid", None
    return "ready", badge


def _emit_native_general_ops(
    scene: _SceneAssembler,
    prepared: _PreparedGeneralDisplayList,
    ops: tuple[GeneralPrefabOp, ...],
) -> None:
    for op in ops:
        _emit_native_general_op(scene, prepared, op)


def _emit_native_general_op(
    scene: _SceneAssembler,
    prepared: _PreparedGeneralDisplayList,
    op: GeneralPrefabOp,
) -> None:
    if isinstance(op, GeneralSpriteOp):
        _emit_native_general_sprite(scene, prepared, op)
        return
    if isinstance(op, GeneralSpriteChoiceOp):
        _emit_native_general_sprite_choice(scene, prepared, op)
        return
    if isinstance(op, GeneralRoundedRectOp):
        _emit_native_general_rounded_rect(scene, op)
        return
    if isinstance(op, GeneralAssetImageOp):
        _emit_native_general_asset(scene, prepared, op)
        return
    if isinstance(op, GeneralViewportOp):
        with scene.builder.group(offset=op.offset, size=op.viewport_size, clip={"kind": "rect"}):
            _emit_native_general_ops(scene, prepared, op.children)
        return
    if not isinstance(op, GeneralTextOp):
        raise TypeError(f"unsupported GeneralContentView display-list op: {type(op).__name__}")
    _emit_native_general_text(scene, prepared, op)


def _emit_native_general_asset(
    scene: _SceneAssembler,
    prepared: _PreparedGeneralDisplayList,
    op: GeneralAssetImageOp,
) -> None:
    asset_path = prepared.resource_paths[id(op)]
    if asset_path is None:
        if op.fallback is not None:
            _emit_native_general_rounded_rect(scene, op.fallback)
        return
    pos, size = _general_op_geometry(op.rect)
    sampling = "pillow_lanczos" if op.sampling == "lanczos" else _GENERAL_SAMPLING_MAP[op.sampling]
    if op.clip_radius is None:
        scene.builder.image(asset_path, pos, size, fit=op.fit, sampling=sampling)
        return
    # The legacy composer multiplies a discrete ImageDraw L mask into the resized alpha.
    # ``pillow_rrect`` reproduces that contract without a request-local Pillow raster.
    with scene.builder.group(offset=pos, size=size, clip=clip_pillow_rrect(op.clip_radius)):
        scene.builder.image(asset_path, (0, 0), size, fit=op.fit, sampling=sampling)


def _emit_native_general_sprite_choice(
    scene: _SceneAssembler,
    prepared: _PreparedGeneralDisplayList,
    op: GeneralSpriteChoiceOp,
) -> None:
    asset_path = prepared.resource_paths[id(op)]
    if asset_path is None:
        if op.fallback_text is not None:
            _emit_native_general_text(scene, prepared, op.fallback_text)
        return
    pos, size = _general_op_geometry(op.rect)
    tint = image_tint(unity_tint_rgba(op.tint), "recolor") if op.tint is not None else None
    scene.builder.image(asset_path, pos, size, sampling=_GENERAL_SAMPLING_MAP[op.sampling], tint=tint)


def _emit_native_general_sprite(
    scene: _SceneAssembler,
    prepared: _PreparedGeneralDisplayList,
    op: GeneralSpriteOp,
) -> None:
    asset_path = prepared.resource_paths[id(op)]
    if asset_path is None:
        if op.fallback is not None:
            _emit_native_general_rounded_rect(scene, op.fallback)
        return
    if asset_path.startswith(_EMBEDDED_GENERAL_SPRITE):
        asset_path = scene.embedded_sprite_ref(asset_path.removeprefix(_EMBEDDED_GENERAL_SPRITE))
    # Unity places UI graphics at their exact (fractional) RectTransform rects and samples
    # atlas sprites bilinearly.
    left, top, right, bottom = op.rect
    pos, size = (left, top), (max(0.0, right - left), max(0.0, bottom - top))
    tint = image_tint(unity_tint_rgba(op.tint), "recolor") if op.tint is not None else None
    if op.sliced_border is not None:
        scene.builder.sliced_image(path=asset_path, pos=pos, size=size, border=op.sliced_border, tint=tint)
        return
    sampling = "nearest" if op.sampling == "nearest" else "linear"
    scene.builder.image(asset_path, pos, size, sampling=sampling, tint=tint)


def _emit_native_general_text(
    scene: _SceneAssembler,
    prepared: _PreparedGeneralDisplayList,
    op: GeneralTextOp,
) -> None:
    align, baseline = prepared.text_placements[id(op)]
    scene.builder.text(
        op.text,
        (float(op.pos[0]), baseline),
        "bold",
        float(op.size),
        align=align,
        baseline="alphabetic",
        fill=op.fill,
        letter_spacing=float(op.letter_spacing),
        font_name=_NativeGeneralTextMetrics.font_ir_name(op.font),
    )


def _emit_native_general_rounded_rect(scene: _SceneAssembler, op: GeneralRoundedRectOp) -> None:
    left, top, right, bottom = op.rect
    if op.round_coordinates:
        left, top, right, bottom = (round(value) for value in (left, top, right, bottom))
    scene.builder.roundrect(
        (left, top),
        (max(0.0, right - left), max(0.0, bottom - top)),
        op.radius,
        fill=op.fill,
        stroke=op.outline,
        stroke_width=op.width,
    )


def _general_op_geometry(rect: tuple[float, float, float, float]) -> tuple[tuple[int, int], tuple[int, int]]:
    left, top, right, bottom = rect
    return (round(left), round(top)), (max(1, round(right - left)), max(1, round(bottom - top)))


def _prepare_native_general_display_list(
    renderer: PNGRenderer,
    metrics: _NativeGeneralTextMetrics,
    display_list: GeneralPrefabDisplayList,
) -> _PreparedGeneralDisplayList | None:
    resource_paths: dict[int, str | None] = {}
    text_placements: dict[int, tuple[str, float]] = {}
    for op in _walk_general_ops(display_list.ops):
        if not _prepare_native_general_op(renderer, metrics, op, resource_paths, text_placements):
            return None
    return _PreparedGeneralDisplayList(display_list, resource_paths, text_placements)


def _prepare_native_general_op(
    renderer: PNGRenderer,
    metrics: _NativeGeneralTextMetrics,
    op: GeneralPrefabOp,
    resource_paths: dict[int, str | None],
    text_placements: dict[int, tuple[str, float]],
) -> bool:
    op_key = id(op)
    if isinstance(op, GeneralSpriteOp):
        ready, resource_paths[op_key] = _resolve_native_general_sprite(renderer, op)
        return ready
    if isinstance(op, GeneralSpriteChoiceOp):
        ready, resource_paths[op_key] = _resolve_native_general_sprite_choice(renderer, op)
        if ready and resource_paths[op_key] is None and op.fallback_text is not None:
            text_placements[id(op.fallback_text)] = metrics.text_placement(op.fallback_text)
        return ready
    if isinstance(op, GeneralAssetImageOp):
        ready, resource_paths[op_key] = _resolve_native_general_asset(op)
        return ready
    if isinstance(op, GeneralTextOp):
        text_placements[op_key] = metrics.text_placement(op)
        return True
    return isinstance(op, (GeneralRoundedRectOp, GeneralViewportOp))


def _resolve_native_general_asset(op: GeneralAssetImageOp) -> tuple[bool, str | None]:
    if op.fit == "cover" and op.align != (0.5, 0.5):
        # IR Image cover is deliberately centered. A future non-centered display-list
        # operation must decline instead of silently changing its crop.
        return False, None
    status, asset_path = _existing_native_asset(op.path)
    if status == "ready":
        return True, asset_path
    if status == "outside" or op.resource_policy == "required":
        return False, None
    return True, None


def _resolve_native_general_sprite_choice(
    renderer: PNGRenderer,
    op: GeneralSpriteChoiceOp,
) -> tuple[bool, str | None]:
    for name in op.names:
        path = renderer.unity_ui_sprite_path(name)
        if path is None:
            continue
        asset_path = _relative_asset_path(path)
        return asset_path is not None, asset_path
    return True, None


def _resolve_native_general_sprite(renderer: PNGRenderer, op: GeneralSpriteOp) -> tuple[bool, str | None]:
    path = renderer.unity_ui_sprite_path(op.name)
    if path is None:
        if general_ui_sprite_png(op.name) is not None:
            return True, f"{_EMBEDDED_GENERAL_SPRITE}{op.name}"
        return op.resource_policy != "required", None
    asset_path = _relative_asset_path(path)
    return asset_path is not None, asset_path


def _walk_general_ops(ops: tuple[GeneralPrefabOp, ...]):
    for op in ops:
        yield op
        if isinstance(op, GeneralViewportOp):
            yield from _walk_general_ops(op.children)


def _build_native_general_display_list(
    renderer: PNGRenderer,
    file_name: str,
    metrics: _NativeGeneralTextMetrics,
) -> GeneralPrefabDisplayList | None:
    return build_general_prefab_display_list(
        file_name,
        size=GENERAL_NATIVE_SIZES[file_name],
        profile_context=renderer.profile_context,
        labels=_native_general_labels(renderer),
        metrics=metrics,
        palette=GENERAL_PREFAB_PALETTE,
        asset_paths=_native_general_asset_paths(renderer, file_name),
        music_difficulties=GENERAL_MUSIC_DIFFICULTIES,
        story_favorite_resources=renderer.story_favorite_resources,
        total_power_limit=renderer.current_event_total_power_limit(),
    )


def _native_general_labels(renderer: PNGRenderer) -> dict[str, str]:
    return renderer.general_labels()


def _native_general_asset_paths(renderer: PNGRenderer, file_name: str) -> dict[str, Path | None]:
    if file_name == "ChallengeLive":
        return _native_challenge_live_asset_paths(renderer)
    if file_name in {"CharacterRankAndChallengeStage", "CharacterRankAndChallengeStageScroll"}:
        return _native_character_rank_asset_paths(renderer)
    if file_name == "StoryFavorite":
        return _native_story_favorite_asset_paths(renderer)
    return {}


def _native_story_favorite_asset_paths(renderer: PNGRenderer) -> dict[str, Path | None]:
    stories = renderer.profile_context.get("userStoryFavorites") or []
    if not isinstance(stories, list):
        return {}
    return {
        story_favorite_asset_key(story): renderer.story_favorite_image_path(story)
        for story in stories
        if isinstance(story, dict)
    }


def _native_character_rank_asset_paths(renderer: PNGRenderer) -> dict[str, Path | None]:
    return {
        f"character_rank_icon:{character_id}": renderer.chara_icon_path(character_id)
        for _nickname, character_id in CHARA_LIST
        if character_id is not None
    }


def _native_challenge_live_asset_paths(renderer: PNGRenderer) -> dict[str, Path | None]:
    data = renderer.profile_context.get("userChallengeLiveSoloResult") or {}
    if not isinstance(data, dict):
        return {}
    character_id = int(data.get("characterId", 0) or 0)
    return {"challenge_character_icon": renderer.chara_icon_path(character_id)}


@dataclass(frozen=True, slots=True)
class _PreparedGeneralDisplayList:
    display_list: GeneralPrefabDisplayList
    resource_paths: dict[int, str | None]
    text_placements: dict[int, tuple[str, float]]


def _emit_native_card_general_contents(
    scene: _SceneAssembler,
    outer_size: tuple[int, int],
    prepared_cards: list[tuple[_PreparedCardDisplayList, tuple[int, int]]],
) -> None:
    for prepared, (left, top) in prepared_cards:
        display_list = prepared.display_list
        render_size = display_list.render_size or display_list.size
        if display_list.size == outer_size and (left, top) == (0, 0):
            _emit_prepared_card_ops(scene, prepared)
            continue
        with scene.builder.unity_subscene(
            size=display_list.size,
            anchor=(left + render_size[0] / 2.0, top + render_size[1] / 2.0),
            object_scale=(
                render_size[0] / display_list.size[0],
                render_size[1] / display_list.size[1],
            ),
            post_scale=(1.0, 1.0),
            rotation=0.0,
            sampling={
                "nearest": "nearest",
                "bilinear": "linear",
                "bicubic": "catmull_rom",
                "lanczos": "pillow_lanczos",
            }[display_list.final_sampling],
        ):
            _emit_prepared_card_ops(scene, prepared)


def _prepare_native_deck_cards(
    renderer: PNGRenderer,
    metrics: _NativeGeneralTextMetrics | None,
) -> list[tuple[_PreparedCardDisplayList, tuple[int, int]]] | None:
    display_lists = _profile_deck_display_lists(renderer)
    if display_lists is None:
        return None
    card_w, card_h = display_lists[0].render_size or display_lists[0].size
    gap = max(0.0, (GENERAL_NATIVE_SIZES["Deck"][0] - card_w * 5) / 4.0)
    start_x = max(0.0, (GENERAL_NATIVE_SIZES["Deck"][0] - (card_w * 5 + gap * 4)) / 2.0)
    top = GENERAL_NATIVE_SIZES["Deck"][1] - card_h
    prepared_cards: list[tuple[_PreparedCardDisplayList, tuple[int, int]]] = []
    for index, display_list in enumerate(display_lists):
        prepared = _prepare_native_card_display_list(display_list, metrics)
        if prepared is None:
            return None
        prepared_cards.append((prepared, (round(start_x + index * (card_w + gap)), round(top))))
    return prepared_cards


def _profile_deck_display_lists(renderer: PNGRenderer) -> list[CardDisplayList] | None:
    deck = renderer.profile_context.get("userDeck") or {}
    if not isinstance(deck, dict):
        return None
    display_lists: list[CardDisplayList] = []
    for index in range(5):
        card_id = int(deck.get(f"member{index + 1}", 0) or 0)
        display_list = renderer.build_profile_deck_card_display_list(card_id, leader=index == 0)
        display_lists.append(
            display_list or renderer.build_empty_profile_deck_card_display_list(GENERAL_DECK_CARD_RENDER_SIZE)
        )
    return display_lists


def _prepare_native_leader_card(
    renderer: PNGRenderer,
    metrics: _NativeGeneralTextMetrics | None,
) -> list[tuple[_PreparedCardDisplayList, tuple[int, int]]] | None:
    deck = renderer.profile_context.get("userDeck") or {}
    card_id = int(deck.get("leader", 0) or 0) if isinstance(deck, dict) else 0
    if card_id <= 0:
        return None
    display_list = renderer.build_profile_leader_card_display_list(card_id)
    prepared = _prepare_native_card_display_list(display_list, metrics) if display_list is not None else None
    return [(prepared, (0, 0))] if prepared is not None else None


def _native_card_general_name(renderer: PNGRenderer, content: Any) -> str | None:
    if content.kind != "general" or not content.object_data.get("visible", False):
        return None
    resource_for = getattr(renderer, "image_resource_for", None)
    if not callable(resource_for) or not callable(getattr(renderer, "general_font_path", None)):
        return None
    file_name = str(resource_for("general", content.item).get("fileName", "") or "")
    return file_name if file_name in _NATIVE_CARD_GENERAL_PREFABS else None


def _emit_prepared_card_sprite(
    scene: _SceneAssembler,
    prepared: _PreparedCardDisplayList,
    op: CardSpriteOp,
) -> None:
    asset_path = prepared.asset_paths.get(id(op))
    if asset_path is None:
        return
    if asset_path.startswith(f"mem:{_EMBEDDED_CARD_SPRITE}") and op.resource.embedded_png is not None:
        scene.mem_images.setdefault(asset_path.removeprefix("mem:"), op.resource.embedded_png)
        source_size = _png_bytes_size(op.resource.embedded_png)
    else:
        source_size = _png_header_size(ASSETS_BASE_DIR / asset_path)
    rect = op.rect
    if op.preserve_aspect_pivot is not None and source_size:
        rect = unity_preserve_aspect_rect(rect, source_size, op.preserve_aspect_pivot)
    left, top, right, bottom = rect
    scene.builder.image(
        asset_path,
        (round(left), round(top)),
        (max(1, round(right - left)), max(1, round(bottom - top))),
        sampling=_CARD_SAMPLING_MAP[op.sampling],
    )


def _emit_prepared_card_text(
    scene: _SceneAssembler,
    prepared: _PreparedCardDisplayList,
    op: CardTextOp,
) -> None:
    align, baseline = prepared.text_placements[id(op)]
    scene.builder.text(
        op.text,
        (float(op.pos[0]), baseline),
        "bold",
        float(op.size),
        align=align,
        baseline="alphabetic",
        fill=op.fill,
        font_name=_GENERAL_FONT_IR_NAME,
    )


def _emit_prepared_card_rect(scene: _SceneAssembler, op: CardRectOp) -> None:
    left, top, right, bottom = op.rect
    if op.round_coordinates:
        left, top, right, bottom = (round(value) for value in (left, top, right, bottom))
    size = (max(0.0, right - left), max(0.0, bottom - top))
    if op.radius > 0.0:
        scene.builder.roundrect(
            (left, top),
            size,
            op.radius,
            fill=op.fill,
            stroke=op.outline,
            stroke_width=op.width,
        )
        return
    scene.builder.rect(
        (left, top),
        size,
        fill=op.fill,
        stroke=op.outline,
        stroke_width=op.width,
        blend=op.blend,
    )


def _emit_prepared_card_cover_art(
    scene: _SceneAssembler,
    prepared: _PreparedCardDisplayList,
    op: CardCoverArtOp,
) -> None:
    display_list = prepared.display_list
    cover_w = max(1, round(op.cover_size[0]))
    cover_h = max(1, round(op.cover_size[1]))
    crop_left = max(0, round((cover_w - display_list.size[0]) * op.crop_align[0]))
    crop_top = max(0, round((cover_h - display_list.size[1]) * op.crop_align[1]))
    scene.builder.image(
        prepared.asset_paths[id(op)],
        (-crop_left, -crop_top),
        (cover_w, cover_h),
        fit="cover",
        sampling=_CARD_SAMPLING_MAP[op.sampling],
        blend=op.blend,
        source_rect=op.source_rect,
    )


def _prepare_native_card_op(
    op: Any,
    metrics: _NativeGeneralTextMetrics | None,
    asset_paths: dict[int, str],
    text_placements: dict[int, tuple[str, float]],
) -> bool:
    if isinstance(op, CardAlphaMaskOp):
        # No active card path uses the legacy mask hook. Its rounded fallback and
        # alpha-multiply contract need a dedicated shared native primitive.
        return False
    if isinstance(op, CardCoverArtOp):
        return _prepare_native_card_cover(op, asset_paths)
    if isinstance(op, CardSpriteOp):
        return _prepare_native_card_sprite(op, asset_paths)
    if isinstance(op, CardTextOp):
        return _prepare_native_card_text(op, metrics, text_placements)
    return _prepare_native_card_rect(op)


def _prepare_native_card_rect(op: Any) -> bool:
    if not isinstance(op, CardRectOp):
        return False
    if op.radius <= 0.0 or op.blend != "src":
        return True
    translucent = (op.fill is not None and op.fill[3] < 255) or (op.outline is not None and op.outline[3] < 255)
    # RoundRect has no Porter-Duff Src switch yet.
    return not translucent


def _prepare_native_card_text(
    op: CardTextOp,
    metrics: _NativeGeneralTextMetrics | None,
    text_placements: dict[int, tuple[str, float]],
) -> bool:
    if metrics is None or op.font.name != "general" or not op.font.bold:
        return False
    text_placements[id(op)] = metrics.anchor_placement(
        text=op.text,
        pos=op.pos,
        size=op.size,
        anchor=op.anchor,
    )
    return True


def _prepare_native_card_sprite(op: CardSpriteOp, asset_paths: dict[int, str]) -> bool:
    status, asset_path = _existing_native_asset(op.resource.path)
    if status == "outside":
        return False
    if status != "ready" and op.resource.embedded_png is not None:
        asset_paths[id(op)] = f"mem:{_EMBEDDED_CARD_SPRITE}{op.resource.name}"
        return True
    if status != "ready":
        fallback_status, asset_path = _existing_native_asset(op.resource.fallback_path)
        if fallback_status == "outside":
            return False
        status = fallback_status
    if status == "ready" and asset_path is not None:
        asset_paths[id(op)] = asset_path
        return True
    return op.resource.resource_policy != "required"


def _prepare_native_card_cover(op: CardCoverArtOp, asset_paths: dict[int, str]) -> bool:
    status, asset_path = _existing_native_asset(op.path)
    if status != "ready" or asset_path is None:
        return False
    if op.cover_align != (0.5, 0.5):
        # Render IR Cover currently centers its source crop.
        return False
    asset_paths[id(op)] = asset_path
    return True


def _is_empty_text_noop(renderer: PNGRenderer, content: Any) -> bool:
    """Return whether a visible text item has no drawable source characters.

    The compatibility renderer returns ``None`` for an empty/whitespace-only item. Treating that
    as a missing element made an otherwise complete native scene fall back to Pillow, which then
    drew exactly nothing. Keep tagged whitespace out of this shortcut because underline/strike
    tags can make spaces visible; the raw whitespace-only case is unambiguously a no-op.
    """

    if content.kind != "text" or not content.object_data.get("visible", False):
        return False
    text = str(content.item.get("text", ""))
    return not text.strip() and "<" not in text and ">" not in text


# Phrases the native renderer uses when a scene, node, mask or buffer would exceed one of its size limits
# (e.g. "... would retain or allocate N bytes; scene limit is 268435456", "vector coverage exceeds node
# pixel/dimension limit", "... byte count overflow"). Matched case-insensitively against the error message.
_NATIVE_LIMIT_MARKERS = ("scene limit", "limit is", "limit exceeded", "exceeds", "exceed raster", "overflow")
_NATIVE_ERROR_LOG_LIMIT = 500


def _is_native_limit_error(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _NATIVE_LIMIT_MARKERS)


def _classify_native_render_error(cause: BaseException) -> None:
    """Log a native ``render_scene`` failure and tag a size-limit failure as ``content_too_large``.

    The native message (stage + sizes, never request secrets) is the only clue to why a scene failed, so it
    is logged at ERROR. A scene that exceeds a native size limit is the card's content being too large, not
    a renderer fault: the code lets the caller tell it apart. The limits themselves are unchanged.
    """
    message = str(cause)
    limit = _is_native_limit_error(message)
    if len(message) > _NATIVE_ERROR_LOG_LIMIT:
        message = message[:_NATIVE_ERROR_LOG_LIMIT] + "..."
    logger.error(
        "custom_profile_card native_render failed error_type=%s content_too_large=%s message=%s",
        type(cause).__name__,
        limit,
        message,
    )
    if limit and getattr(cause, RENDER_ERROR_CODE_ATTR, None) is None:
        try:
            setattr(cause, RENDER_ERROR_CODE_ATTR, CONTENT_TOO_LARGE)
        except (AttributeError, TypeError):
            pass


class _CustomProfileSkiaStageError(Exception):
    """Internal carrier for a sanitized failure stage and any completed scene report."""

    def __init__(self, stage: str, *, report: CustomProfileSceneReport | None = None) -> None:
        super().__init__(stage)
        self.stage = stage
        self.report = report


class CustomProfileSkiaAttempt:
    """One deferred Custom Profile backend outcome.

    The route commits this only after it knows the final HTTP result. A request rejected with
    the canonical 400 is not production render traffic and must not poison the pure-Skia gate;
    a Skia failure recovered by a successful Pillow response is still recorded as ``error``.
    Direct render/parity callers use :func:`try_render_custom_profile_card_payload`, which
    commits immediately and preserves the historical payload-or-None contract.
    """

    def __init__(
        self,
        payload: EncodedImagePayload | None,
        outcome: str,
        *,
        report: CustomProfileSceneReport | None = None,
        error_stage: str | None = None,
        error_type: str | None = None,
        exception_diagnostic: dict[str, Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.payload = payload
        self.outcome = outcome
        self.report = report
        self.error_stage = error_stage
        self.error_type = error_type
        self.exception_diagnostic = exception_diagnostic
        self.error = error
        self._record_lock = threading.Lock()
        self._recorded = False

    def tag_backend(self) -> None:
        """Make response/performance logs reflect this attempt before encoding starts."""

        _tag_backend(self.outcome, self.payload)

    def record(self, final_http_status: int | None = None) -> None:
        """Commit aggregate metrics exactly once."""

        with self._record_lock:
            if self._recorded:
                return
            self._recorded = True
        if self.outcome == OUTCOME_ERROR:
            logger.error(
                "custom_profile_card backend=skia committed_error stage=%s error_type=%s",
                self.error_stage or "unknown",
                self.error_type or "unknown",
            )
        if self.outcome == OUTCOME_ERROR or (
            self.outcome == OUTCOME_FALLBACK
            and (self.exception_diagnostic is not None or (self.report is not None and not self.report.complete))
        ):
            persist_custom_profile_diagnostic(
                outcome=self.outcome,
                stage=self.error_stage or ("scene_coverage" if self.report is not None else "unknown"),
                error_type=self.error_type,
                exception=self.exception_diagnostic,
                scene_metrics=self.report.metrics() if self.report is not None else None,
                final_http_status=final_http_status,
            )
        if self.report is not None:
            record_scene_completeness(CUSTOM_PROFILE_ENDPOINT, self.report.metrics())
        _record(
            self.outcome,
            self.payload,
            error_stage=self.error_stage,
        )

    def reject(self) -> None:
        """Finalize a rejected request without counting it as production render traffic."""

        with self._record_lock:
            if self._recorded:
                return
            self._recorded = True
        if self.outcome == OUTCOME_ERROR:
            logger.warning(
                "custom_profile_card backend=skia rejected_request stage=%s error_type=%s",
                self.error_stage or "unknown",
                self.error_type or "unknown",
            )


def _tag_backend(outcome: str, payload: EncodedImagePayload | None = None) -> None:
    """Set request/log backend metadata without committing aggregate counters."""
    from src.core.debug import set_render_backend

    backend = backend_for_outcome(outcome)
    set_render_backend(backend)
    if payload is not None:
        payload.backend = backend


class _NativeAssetInfoUnavailable(RuntimeError):
    """The installed wheel cannot provide Pillow-free asset dimensions."""
