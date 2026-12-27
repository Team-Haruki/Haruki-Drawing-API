"""IRPainter — a ``Painter``-API-compatible shim that records Render IR instead of
rasterizing with Pillow.

The plot.py widget tree (and direct-Painter drawers) render by calling a small set of
``Painter`` primitives. Implementing that API over the shared coordinate context lets the
same widget tree emit a declarative IR scene (built via :class:`IRBuilder`) that the Rust
``render_scene`` interpreter draws — without touching any drawer. The widgets resolve their
own layout to concrete coordinates before calling us, so we only translate each call.

Coordinates: widgets pass positions in the current region's local space; we flatten to
absolute by adding ``self.offset`` (the same offset ``Painter.add_operation`` would capture).

Pristine images loaded by ``get_img_from_path`` retain their asset provenance and are emitted
as relative paths, letting Rust reuse its process-wide image cache. Generated or modified
images are shipped as ``mem:<key>`` images (see the renderer's mem-image support).

Anything not yet expressible raises :class:`SkiaUnsupported`; callers catch it and fall back
to the Pillow path, so coverage can grow incrementally without breaking endpoints.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import emoji

if TYPE_CHECKING:
    from PIL import Image

from src.core.missing_asset_telemetry import (
    MISSING_VANISHED,
    begin_nested_missing_asset_scope,
    end_missing_asset_scope,
    record_missing_asset,
)
from src.core.pillow_telemetry import (
    PILLOW_TOUCH_IRPAINTER_MEM_RASTER,
    PILLOW_TOUCH_IRPAINTER_PIL_IMAGE,
    record_pillow_touch,
)
from src.sekai.base.image_source import (
    AssetImageRef,
    EmbeddedImageBytes,
    EncodedImageRef,
    MissingImageRef,
    NativeRasterImageRef,
    get_pristine_image_asset_path,
    is_pillow_image,
    missing_image_ref,
    native_image_memory,
    resolve_existing_asset_path,
)
from src.sekai.base.paint_context import PaintContext
from src.sekai.base.paint_types import (
    AdaptiveTextColor,
    FontDesc,
    LinearGradient,
    RadialGradient,
    _iter_image_bg_placements,
)
from src.sekai.base.placeholder import placeholder_variant
from src.sekai.base.triangle_bg import build_triangle_bg
from src.sekai.skia_renderer.ir_builder import (
    IRBuilder,
    adaptive_color,
    clip_rrect,
    image_shadow,
    image_tint,
    linear_gradient,
    radial_gradient,
)


class SkiaUnsupported(RuntimeError):
    """Raised when a Painter op cannot be faithfully expressed as IR (→ Pillow fallback)."""


def _rgba(color: Any) -> tuple[int, int, int, int]:
    c = tuple(int(v) for v in color)
    if len(c) == 3:
        return (c[0], c[1], c[2], 255)
    return (c[0], c[1], c[2], c[3])


def _image_bg_tint(fade: float):
    if fade <= 0:
        return None
    multiplier = int(max(0.0, min(1.0, 1.0 - float(fade))) * 255)
    return image_tint((multiplier, multiplier, multiplier, 255), "multiply")


def _image_bg_blur_sigma(blur: bool, source_scale: tuple[float, float]):
    return (3.0 * source_scale[0], 3.0 * source_scale[1]) if blur else None


class IRPainter(PaintContext):
    def __init__(
        self,
        size: tuple[int, int],
        *,
        assets_base_dir: str,
        font_dir: str,
        default_font: str,
        bold_font: str,
        heavy_font: str | None = None,
        emoji_font: str | None = None,
        bg_hour: float = 12.0,
        export_format: str = "png",
        jpg_quality: int = 90,
        text_engine: str = "skia",
    ) -> None:
        super().__init__(size=size)
        if text_engine not in {"skia", "freetype_basic"}:
            raise ValueError(f"unsupported widget text engine: {text_engine}")
        self._text_engine = text_engine
        self._assets_base_dir = Path(assets_base_dir).resolve()
        # The canvas size, captured once: Painter mutates ``self.size`` per queued op, and the
        # triangle background is a scene-level node that must be generated at canvas dimensions.
        self._canvas_size = (int(size[0]), int(size[1]))
        self._b = IRBuilder(
            size[0],
            size[1],
            assets_base_dir=assets_base_dir,
            font_dir=font_dir,
            default_font=default_font,
            bold_font=bold_font,
            heavy_font=heavy_font,
            emoji_font=emoji_font,
            export_format=export_format,
            jpg_quality=jpg_quality,
        )
        self._default_name = default_font
        self._bold_name = bold_font
        self._heavy_name = heavy_font
        self._bg_hour = bg_hour
        self._mem_images: dict[str, bytes] = {}
        # id(img) -> (img, key). Holding the PIL image keeps its id() from being
        # recycled by the allocator mid-draw — without the strong reference a GC'd
        # temporary image could alias a later image and paste the wrong pixels.
        self._mem_by_id: dict[int, tuple[Any, str]] = {}
        # push_clip_roundrect/push_mask open an IR Group whose children are group-relative;
        # _abs subtracts the accumulated origin so widget coords stay untouched.
        self._group_origin: tuple[float, float] = (0.0, 0.0)
        self._group_origin_stack: list[tuple[str, tuple[float, float]]] = []
        self._canvas_subtree_index = 0
        # Validate shared font/asset dependencies once per scene, never across requests.
        self._fragment_dependency_signatures = {}

    # ---- output ----

    @property
    def builder(self) -> IRBuilder:
        """The scene builder, for callers that splice this tree into a larger scene
        (see ``skia_renderer.canvas.build_canvas_ir``). Check :meth:`assert_balanced` first."""
        return self._b

    @property
    def mem_images(self) -> dict[str, Any]:
        """Runtime images referenced as ``mem:<key>``; pass to ``native.render_scene``."""
        return self._mem_images

    def assert_balanced(self) -> None:
        if self._group_origin_stack:
            raise SkiaUnsupported("unbalanced push_clip_roundrect/push_mask")

    def build_scene(self) -> tuple[dict, dict[str, Any]]:
        self.assert_balanced()
        return self._b.build(), self._mem_images

    # ---- region model (translation only; restore guards the missing self.img) ----

    def restore_region(self, depth: int = 1):
        if not self.region_stack:
            self.offset = (0, 0)
            self.size = (self._b.width, self._b.height)
            self.w, self.h = self.size
        else:
            self.offset, self.size = self.region_stack.pop()
            self.w, self.h = self.size
        if depth > 1:
            return self.restore_region(depth - 1)
        return self

    # ---- helpers ----

    def _abs(self, pos) -> tuple[float, float]:
        return (
            pos[0] + self.offset[0] - self._group_origin[0],
            pos[1] + self.offset[1] - self._group_origin[1],
        )

    def _font(self, font) -> tuple[str, float, str | None]:
        """Map a FontDesc / PIL Font to (role, size, font_name)."""
        if isinstance(font, FontDesc):
            path, size = font.path, font.size
        else:
            path, size = getattr(font, "path", None), getattr(font, "size", None)
            if path is None or size is None:
                raise SkiaUnsupported("text font is not a FontDesc and lacks path/size")
            # Keep the actual face path: stripping directories/extensions can
            # silently substitute a different font with the same basename.
        if path == self._default_name:
            return "default", size, None
        if path == self._bold_name:
            return "bold", size, None
        if self._heavy_name and path == self._heavy_name:
            return "heavy", size, None
        # Arbitrary font: register it in the scene's extra map and address by name.
        self._b._fonts.setdefault("extra", {})[path] = path
        return "default", size, path

    def _mem_image(self, img: Image.Image) -> str:
        """Capture a runtime PIL image once as raw RGBA and return its ``mem:<key>`` ref.

        Raw transport (``(w, h, rgba_bytes)``) skips PNG encode/decode — ~1.6x faster
        end-to-end than shipping PNG, since the pixels are already in hand.
        """
        entry = self._mem_by_id.get(id(img))
        if entry is not None and entry[0] is img:
            return f"mem:{entry[1]}"
        record_pillow_touch(PILLOW_TOUCH_IRPAINTER_MEM_RASTER)
        key = f"m{len(self._mem_images)}"
        rgba = img if img.mode == "RGBA" else img.convert("RGBA")
        self._mem_images[key] = (rgba.width, rgba.height, rgba.tobytes())
        self._mem_by_id[id(img)] = (img, key)
        return f"mem:{key}"

    def _encoded_image_ref(self, img: EncodedImageRef) -> str:
        entry = self._mem_by_id.get(id(img))
        if entry is not None and entry[0] is img:
            return f"mem:{entry[1]}"
        if isinstance(img.data, EmbeddedImageBytes):
            # Package constant: a stable, content-naming key (fragment cache keys see the name).
            key = f"embedded.{img.data.name}"
        else:
            key = f"m{len(self._mem_images)}"
        # Plain bytes → decoded Rust-side (MemImage::Encoded); no Python decode at all.
        self._mem_images[key] = img.data
        self._mem_by_id[id(img)] = (img, key)
        return f"mem:{key}"

    def _asset_image_ref(self, img: Any) -> str | None:
        source = get_pristine_image_asset_path(img)
        if source is None:
            return None
        resolved = resolve_existing_asset_path(source)
        if resolved is None:
            return None
        try:
            relative = resolved.relative_to(self._assets_base_dir)
        except ValueError:
            return None
        if not relative.parts or any(part in ("", ".", "..") for part in relative.parts):
            return None
        return relative.as_posix()

    def _image_ref(self, img: Any) -> str:
        if is_pillow_image(img):
            # Count the boundary even when a pristine cached PIL image can be replaced with
            # its asset path. That request still depends on Pillow producing the source object.
            record_pillow_touch(PILLOW_TOUCH_IRPAINTER_PIL_IMAGE)
        if isinstance(img, MissingImageRef):
            entry = self._mem_by_id.get(id(img))
            if entry is not None and entry[0] is img:
                return f"mem:{entry[1]}"
            from .placeholder import render_placeholder

            encoded = render_placeholder(img)
            ref = self._image_ref(encoded)
            self._mem_by_id[id(img)] = (img, ref.removeprefix("mem:"))
            return ref
        if isinstance(img, (EncodedImageRef, NativeRasterImageRef)):
            entry = self._mem_by_id.get(id(img))
            if entry is not None and entry[0] is img:
                return f"mem:{entry[1]}"
            if isinstance(img, EncodedImageRef) and isinstance(img.data, EmbeddedImageBytes):
                key = f"embedded.{img.data.name}"  # package constant, see EmbeddedImageBytes
            else:
                key = f"m{len(self._mem_images)}"
            # Encoded inputs decode in Rust; cached immutable pixels use zero-copy raw transport.
            self._mem_images[key] = native_image_memory(img)
            self._mem_by_id[id(img)] = (img, key)
            return f"mem:{key}"
        source = get_pristine_image_asset_path(img)
        if source is not None:
            resolved = resolve_existing_asset_path(source)
            if resolved is not None:
                try:
                    relative = resolved.relative_to(self._assets_base_dir)
                except ValueError:
                    pass
                else:
                    if relative.parts and all(part not in ("", ".", "..") for part in relative.parts):
                        return relative.as_posix()
        if isinstance(img, AssetImageRef):
            if not img.path.is_file():
                # The asset vanished after it was probed; count it like every other placeholder so the
                # response is not reported (and cached) as complete.
                record_missing_asset(MISSING_VANISHED)
                return self._image_ref(missing_image_ref(placeholder_variant(str(img.path))))
            # Root confinement still applies to native file references. For an
            # already authorized external source, transport encoded bytes lazily.
            return self._image_ref(EncodedImageRef(img.path.read_bytes(), img.size, img.mode))
        if not is_pillow_image(img):
            # Unknown raster types cannot be lowered safely. The caller can fall back.
            raise SkiaUnsupported(f"unsupported image source: {type(img)!r}")
        return self._mem_image(img)

    def _fill(self, fill, apos, size):
        """Map a Painter fill (Color / LinearGradient / RadialGradient) to an IR fill."""
        if isinstance(fill, LinearGradient):
            return linear_gradient(
                _rgba(fill.c1),
                _rgba(fill.c2),
                (apos[0] + fill.p1[0] * size[0], apos[1] + fill.p1[1] * size[1]),
                (apos[0] + fill.p2[0] * size[0], apos[1] + fill.p2[1] * size[1]),
                method=fill.method,
            )
        if isinstance(fill, RadialGradient):
            return radial_gradient(
                _rgba(fill.c1),
                _rgba(fill.c2),
                (apos[0] + fill.center[0] * size[0], apos[1] + fill.center[1] * size[1]),
                radius_px=float(fill.radius),
            )
        return _rgba(fill)

    # ---- drawing primitives (emit IR; ignore exclude_on_hash) ----

    def text(self, text, pos, font, fill=(0, 0, 0, 255), align="left", exclude_on_hash=False, *, mask_lerp=False):
        role, size, font_name = self._font(font)
        apos = self._abs(pos)
        adaptive = None
        if isinstance(fill, AdaptiveTextColor):
            adaptive = adaptive_color(
                _rgba(fill.light), _rgba(fill.dark), fill.threshold, pixelwise=bool(getattr(fill, "pixelwise", False))
            )
            fillval: Any = (0, 0, 0, 255)
        elif isinstance(fill, (LinearGradient, RadialGradient)):
            # Gradient text: map the gradient endpoints (fractions of the glyph overlay) to
            # absolute coords over the text bbox, mirroring Painter's gradient-overlay path
            # (overlay = text_size + 10px, composited at pos). The Rust Text node renders the
            # gradient as a glyph-masked shader.
            fillval = self._gradient_text_fill(fill, text, role, size, font_name, apos)
        else:
            fillval = _rgba(fill)
        # Keep ordinary widget text on main's native Skia glyph path. Layout
        # still uses BASIC metrics, as it did on main. Only explicit mask-lerp
        # operations require the native FreeType coverage/rounding contract.
        basic = getattr(font, "layout_engine", 0) == 0
        use_basic = mask_lerp or (self._text_engine == "freetype_basic" and not emoji.emoji_count(text))
        engine = "freetype_basic" if basic and adaptive is None and use_basic else "skia"
        self._b.text(
            text,
            apos,
            role,
            size,
            align=align,
            baseline="cjk_top",
            fill=fillval,
            adaptive=adaptive,
            font_name=font_name,
            engine=engine,
            mask_lerp=mask_lerp,
        )
        return self

    def anchored_text(
        self,
        text,
        pos,
        font,
        fill=(0, 0, 0, 255),
        align="left",
        baseline="ascender",
        exclude_on_hash=False,
    ):
        del exclude_on_hash
        if align not in {"left", "center", "right"} or baseline not in {"ascender", "alphabetic"}:
            raise ValueError(f"unsupported anchored text alignment: {align}/{baseline}")
        role, size, font_name = self._font(font)
        self._b.text(
            text,
            self._abs(pos),
            role,
            size,
            align=align,
            baseline=baseline,
            fill=_rgba(fill),
            font_name=font_name,
        )
        return self

    def _gradient_text_fill(self, fill, text, role, size, font_name, apos):
        """Map a Painter gradient text fill to an absolute-coord IR gradient over the glyph
        overlay (text ink size + 10px padding, anchored at the draw position)."""
        pil_font = self._b._pil_font(role, size, font_name)
        x0, y0, x1, y1 = pil_font.getbbox(text)
        overlay_size = ((x1 - x0) + 10, (y1 - y0) + 10)
        return self._fill(fill, apos, overlay_size)

    def _paste(
        self,
        sub_img,
        pos,
        size,
        alpha,
        use_shadow,
        shadow_width,
        shadow_alpha,
        src_rect=None,
        blend="src_over",
        sampling=None,
        tint=None,
    ):
        apos = self._abs(pos)
        if size:
            w, h = size
        elif src_rect is not None:
            w, h = src_rect[2] - src_rect[0], src_rect[3] - src_rect[1]
        else:
            w, h = sub_img.size
        shadow = (
            image_shadow(alpha=shadow_alpha, offset=(0, 0), sigma=max(0.5, shadow_width / 2), color=(0, 0, 0, 255))
            if use_shadow
            else None
        )
        tint_node = image_tint(_rgba(tint.color), tint.mode) if tint is not None else None
        self._b.image(
            self._image_ref(sub_img),
            apos,
            (w, h),
            fit="stretch",
            alpha=1.0 if alpha is None else float(alpha),
            shadow=shadow,
            source_rect=src_rect,
            blend=blend,
            sampling=sampling or "linear_mipmap",
            tint=tint_node,
        )
        return self

    def paste(
        self,
        sub_img,
        pos,
        size=None,
        use_shadow=False,
        shadow_width=8,
        shadow_alpha=0.6,
        src_rect=None,
        exclude_on_hash=False,
        *,
        sampling=None,
        tint=None,
    ):
        return self._paste(
            sub_img,
            pos,
            size,
            None,
            use_shadow,
            shadow_width,
            shadow_alpha,
            src_rect,
            sampling=sampling,
            tint=tint,
        )

    def paste_canvas(
        self,
        canvas,
        pos,
        size=None,
        use_shadow=False,
        shadow_width=8,
        shadow_alpha=0.6,
        exclude_on_hash=False,
        *,
        sampling=None,
        cache_key=None,
        require_asset_backed=False,
        skip_on_error=False,
        use_alpha_blend=False,
    ):
        del exclude_on_hash, skip_on_error, use_alpha_blend
        # Local import avoids the canvas -> IRPainter -> subtree -> canvas module cycle.
        from src.sekai.skia_renderer.subtree import NativeSubtreeError, lower_canvas_subtree

        parent_scene = self._b.build()
        parent_fonts = parent_scene["fonts"]
        options = {
            "assets_base_dir": parent_scene["assets_base_dir"],
            "font_dir": parent_fonts["dir"],
            "default_font": parent_fonts["default"],
            "bold_font": parent_fonts["bold"],
            "heavy_font": parent_fonts.get("heavy"),
            "emoji_font": parent_fonts.get("emoji"),
            "bg_hour": self._bg_hour,
            "export_format": parent_scene["export_format"],
            "jpg_quality": parent_scene["jpg_quality"],
        }
        fragment = None
        lookup_key = None
        # Pillow-compatible bicubic already produces a discrete resized raster before
        # placement. Skia's other filters blend while sampling: caching that resample
        # against transparency would add a premultiplication rounding step.
        raster_size = (
            tuple(size or canvas._get_self_size()) if sampling == "pillow_bicubic" else canvas._get_self_size()
        )
        fragment_sampling = "pillow_bicubic" if sampling == "pillow_bicubic" else "nearest"
        prepared = getattr(canvas, "_native_prepared_canvas", None)
        if prepared is not None:
            from src.sekai.base.canvas_cache import current_canvas_preparation

            from . import fragment_cache

            if (
                prepared.context is not current_canvas_preparation()
                or prepared.context.options != {k: v for k, v in options.items() if k != "bg_hour"}
                or require_asset_backed
            ):
                raise SkiaUnsupported("prepared canvas used outside its native renderer context")
            # The lease keeps pixels alive across concurrent eviction/clear. Cache
            # natural-size rasters so the same prepared child can be placed at any size.
            fragment = prepared.image
            lookup_key = prepared.key
            raster_size = canvas._get_self_size()
            fragment_sampling = "nearest"
        elif cache_key and not require_asset_backed:
            from . import fragment_cache

            lookup_key = fragment_cache.canvas_fragment_lookup_key(
                cache_key,
                canvas._get_self_size(),
                {
                    **{k: v for k, v in options.items() if k != "bg_hour"},
                    "raster_size": raster_size,
                    "sampling": fragment_sampling,
                },
            )
            fragment = fragment_cache.get_native_fragment_cached(
                lookup_key, bg_hour=self._bg_hour, signatures=self._fragment_dependency_signatures
            )
        subtree = None
        if fragment is None:
            # A prepared child whose own preparation was clean is lowered and drawn in its own missing-asset
            # scope, so the store gate judges this fragment alone, not a placeholder elsewhere in the request.
            # Its misses still reach the request count. Everything else keeps the request-wide gate.
            own_scope = begin_nested_missing_asset_scope() if prepared is not None and prepared.clean else None
            try:
                try:
                    subtree = lower_canvas_subtree(
                        canvas, require_asset_backed=require_asset_backed, renderer_options=options
                    )
                except NativeSubtreeError as exc:
                    raise SkiaUnsupported(str(exc)) from exc
                if lookup_key is not None:
                    fragment = fragment_cache.render_cached_native_fragment(
                        subtree,
                        cache_key or lookup_key,
                        lookup_key=lookup_key,
                        bg_hour=self._bg_hour,
                        isolate=True,
                        raster_size=raster_size,
                        sampling=fragment_sampling,
                    )
            finally:
                if own_scope is not None:
                    end_missing_asset_scope(own_scope)
        natural_size = fragment.size if fragment is not None else subtree.size

        destination_size = natural_size if size is None else size
        shadow = (
            image_shadow(
                alpha=shadow_alpha,
                offset=(0, 0),
                sigma=max(0.5, shadow_width / 2),
                color=(0, 0, 0, 255),
            )
            if use_shadow
            else None
        )
        namespace = f"canvas_subtree.{self._canvas_subtree_index}"
        self._canvas_subtree_index += 1
        # Recreate the N32 snapshot even for an integer 1:1 placement. On x86,
        # drawing raw RGBA directly selects a different Skia blitter than drawing
        # the BGRA subscene snapshot and changes premultiplied rounding.
        with self._b.raster_subscene(
            natural_size=natural_size,
            pos=self._abs(pos),
            dst_size=destination_size,
            sampling=sampling or "linear_mipmap",
            shadow=shadow,
        ):
            if fragment is not None:
                self._b.image(self._image_ref(fragment), (0, 0), natural_size, blend="src", sampling="nearest")
                return self
            try:
                subtree.splice_into(
                    self._b,
                    self._mem_images,
                    namespace=namespace,
                    require_asset_backed=require_asset_backed,
                )
            except NativeSubtreeError as exc:
                raise SkiaUnsupported(str(exc)) from exc
        return self

    def paste_resized_clipped(
        self,
        sub_img,
        pos,
        size,
        clip_rect,
        *,
        blend="src_over",
        sampling=None,
        tint=None,
        exclude_on_hash=False,
    ):
        if blend not in {"paste_lerp", "src_over", "src"}:
            raise SkiaUnsupported(f"unsupported clipped paste blend: {blend!r}")
        clip_left, clip_top, clip_right, clip_bottom = (float(value) for value in clip_rect)
        clip_size = (clip_right - clip_left, clip_bottom - clip_top)
        if clip_size[0] <= 0 or clip_size[1] <= 0:
            return self

        clip_pos = self._abs((clip_left, clip_top))
        image_pos = self._abs(pos)
        tint_node = image_tint(_rgba(tint.color), tint.mode) if tint is not None else None
        self._b.push_group(clip_pos, clip_size, clip={"kind": "rect"})
        try:
            self._b.image(
                self._image_ref(sub_img),
                (image_pos[0] - clip_pos[0], image_pos[1] - clip_pos[1]),
                size,
                fit="stretch",
                blend=blend,
                sampling=sampling or "linear_mipmap",
                tint=tint_node,
            )
        finally:
            self._b.pop_group()
        return self

    def image_bg(self, image, align="c", mode="fit", blur=False, fade=0.1, exclude_on_hash=False):
        """Emit ``ImageBg`` as ordinary Image nodes in the current Painter region.

        The older scene-level ``IRBuilder.image_bg`` can only cover the whole canvas and bypasses
        the target-raster cache. Keeping this on Image nodes preserves arbitrary widget offsets,
        target raster reuse, and the shared-tree rule.
        """
        path = self._image_ref(image)
        tint = _image_bg_tint(fade)
        try:
            placements = _iter_image_bg_placements(self.size, image.size, align, mode)
            for pos, size, source_scale, _ in placements:
                self._b.image(
                    path,
                    self._abs(pos),
                    size,
                    fit="stretch",
                    sampling="catmull_rom",
                    tint=tint,
                    blur_sigma=_image_bg_blur_sigma(blur, source_scale),
                )
        except ValueError as exc:
            raise SkiaUnsupported(str(exc)) from exc
        return self

    def paste_with_alpha_blend(
        self,
        sub_img,
        pos,
        size=None,
        alpha=None,
        use_shadow=False,
        shadow_width=8,
        shadow_alpha=0.6,
        src_rect=None,
        exclude_on_hash=False,
        *,
        sampling=None,
        tint=None,
    ):
        return self._paste(
            sub_img,
            pos,
            size,
            alpha,
            use_shadow,
            shadow_width,
            shadow_alpha,
            src_rect,
            sampling=sampling,
            tint=tint,
        )

    def _push_group(self, kind: str, apos: tuple[float, float]) -> None:
        self._group_origin_stack.append((kind, self._group_origin))
        self._group_origin = (self._group_origin[0] + apos[0], self._group_origin[1] + apos[1])

    def _pop_group(self, kind: str) -> None:
        if not self._group_origin_stack:
            raise SkiaUnsupported(f"pop_{kind} without a matching push")
        opened, origin = self._group_origin_stack.pop()
        if opened != kind:
            raise SkiaUnsupported(f"pop_{kind} closing a {opened} group")
        self._b.pop_group()
        self._group_origin = origin

    def paste_src(
        self,
        sub_img,
        pos,
        size=None,
        src_rect=None,
        exclude_on_hash=False,
        *,
        sampling=None,
        tint=None,
    ):
        # True Porter-Duff Src, same as the Pillow side: the drawn rect REPLACES the destination.
        # Src-over would only agree where the destination is empty, and a public Painter primitive
        # must not depend on the caller honouring a prose caveat to keep the two backends aligned.
        return self._paste(
            sub_img,
            pos,
            size,
            None,
            False,
            0,
            0,
            src_rect,
            blend="src",
            sampling=sampling,
            tint=tint,
        )

    def paste_alpha_crop(self, sub_img, pos, src_rect, alpha_floor, exclude_on_hash=False):
        self._b.image(
            self._image_ref(sub_img),
            self._abs(pos),
            (src_rect[2] - src_rect[0], src_rect[3] - src_rect[1]),
            source_rect=src_rect,
            sampling="nearest",
            blend="src",
            alpha_floor=alpha_floor,
        )
        return self

    def push_clip_roundrect(self, pos, size, radius, corners=(True, True, True, True), exclude_on_hash=False):
        apos = self._abs(pos)
        self._b.push_group(apos, (float(size[0]), float(size[1])), clip=clip_rrect(radius, corners))
        self._push_group("clip", apos)
        return self

    def push_clip_ellipse(self, pos, size, exclude_on_hash=False):
        apos = self._abs(pos)
        self._b.push_group(apos, size, clip={"kind": "ellipse"})
        self._push_group("clip", apos)
        return self

    def pop_clip(self, exclude_on_hash=False):
        self._pop_group("clip")
        return self

    def push_mask(self, mask, pos, size, exclude_on_hash=False):
        # Group{mask} = saveLayer + DstIn, i.e. the layer's alpha times the mask's — the same
        # arithmetic Painter._impl_pop_mask applies with ImageChops.multiply. Its children first
        # render into an identity, same-size UnitySubscene: paste_lerp needs readable destination
        # pixels, while Skia's masked Group is a saveLayer whose pixels are not exposed through
        # the owning Surface. The completed subscene is then masked as one ordinary image.
        apos = self._abs(pos)
        resolved_size = (int(size[0]), int(size[1]))
        self._b.push_group(apos, resolved_size, mask=self._image_ref(mask))
        self._b.push_unity_subscene(
            size=resolved_size,
            anchor=(resolved_size[0] / 2.0, resolved_size[1] / 2.0),
            object_scale=(1.0, 1.0),
            post_scale=(1.0, 1.0),
            rotation=0.0,
            sampling="nearest",
        )
        self._push_group("mask", apos)
        return self

    def pop_mask(self, exclude_on_hash=False):
        self._b.pop_unity_subscene()
        self._pop_group("mask")
        return self

    def shadow_roundrect(self, pos, size, radius, shadow_width=6, shadow_alpha=0.3, exclude_on_hash=False):
        apos = self._abs(pos)
        self._b.shadow(
            apos,
            (float(size[0]), float(size[1])),
            float(radius),
            alpha=float(shadow_alpha),
            offset=(0, 0),
            sigma=max(0.5, shadow_width / 2),
        )
        return self

    def rect(self, pos, size, fill, stroke=None, stroke_width=1, exclude_on_hash=False):
        apos = self._abs(pos)
        self._b.rect(
            apos,
            size,
            fill=self._fill(fill, apos, size),
            stroke=None if stroke is None else _rgba(stroke),
            stroke_width=stroke_width,
        )
        return self

    def roundrect(
        self,
        pos,
        size,
        fill,
        radius,
        stroke=None,
        stroke_width=1,
        corners=(True, True, True, True),
        exclude_on_hash=False,
    ):
        apos = self._abs(pos)
        self._b.roundrect(
            apos,
            size,
            radius,
            fill=self._fill(fill, apos, size),
            corners=corners,
            stroke=None if stroke is None else _rgba(stroke),
            stroke_width=stroke_width,
        )
        return self

    def roundrect_src(self, pos, size, fill, radius, stroke=None, stroke_width=1, exclude_on_hash=False):
        apos = self._abs(pos)
        self._b.roundrect(
            apos,
            size,
            radius,
            fill=None if fill is None else _rgba(fill),
            stroke=None if stroke is None else _rgba(stroke),
            stroke_width=stroke_width,
            replace_pixels=True,
        )
        return self

    def drop_shadow_roundrect(self, pos, size, radius, color, sigma, offset=(0, 0), exclude_on_hash=False):
        self._b.shadow(
            self._abs(pos), size, radius, alpha=1.0, color=_rgba(color), sigma=sigma, offset=offset, straight_rgba=True
        )
        return self

    def vector_path(self, path, pos=(0, 0), exclude_on_hash=False):
        self._b.vector_path(path, self._abs(pos))
        return self

    def vector_text(self, text, pos, exclude_on_hash=False):
        from dataclasses import replace

        path = text.path(pos)
        if text.stroke is not None and text.stroke_width:
            self.vector_path(replace(path, fill=None, stroke=text.stroke, width=text.stroke_width))
        self.vector_path(path)
        return self

    def arc(self, pos, size, start_angle, end_angle, color, width=1, exclude_on_hash=False):
        self._b.arc(self._abs(pos), size, start_angle, end_angle, _rgba(color), width)
        return self

    def pieslice(self, pos, size, start_angle, end_angle, fill, stroke=None, stroke_width=1, exclude_on_hash=False):
        apos = self._abs(pos)
        self._b.pieslice(
            apos,
            size,
            start_angle,
            end_angle,
            fill=self._fill(fill, apos, size),
            stroke=None if stroke is None else _rgba(stroke),
            stroke_width=stroke_width,
        )
        return self

    def blurglass_roundrect(
        self,
        pos,
        size,
        fill,
        radius,
        blur=4,
        shadow_width=6,
        shadow_alpha=0.3,
        corners=(True, True, True, True),
        exclude_on_hash=False,
    ):
        apos = self._abs(pos)
        self._b.blurglass(
            apos,
            size,
            radius,
            fill=self._fill(fill, apos, size),
            shadow_alpha=shadow_alpha,
            blur=float(blur),
            shadow_width=float(shadow_width),
            corners=tuple(corners),
        )
        return self

    def draw_random_triangle_bg(self, time_color, main_hue, size_fixed_rate, exclude_on_hash=False):
        # The same generator Painter calls, the same seed, the same list. The scatter is data;
        # only its rasterization is a backend's business.
        spec = build_triangle_bg(*self._canvas_size, self._bg_hour, bool(time_color), main_hue, size_fixed_rate)
        self._b.triangle_bg(
            tris=[(t.x, t.y, t.rot, t.size, *t.color, t.type) for t in spec.triangles],
            hour=self._bg_hour,
            time_color=bool(time_color),
            main_hue=float(main_hue) if main_hue is not None else 0.0,
        )
        return self
