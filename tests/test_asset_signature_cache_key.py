"""A cached page must notice when the assets it drew have changed on disk.

The Skia payload cache (card/box, card/list) and the composed cache (event_list_entry) keyed on the
REQUEST alone. When an asset is replaced at a path the request already names, the request does not
change, so the key does not change, so the old picture keeps being served -- for up to the cache TTL,
which is a week. Reproduced before the fix: replace one card thumbnail with a solid red square, and
card/list keeps rendering the old thumbnail while the caches are hot; only a cold render sees it.

The nastiest form of this is not an art update but a MISSING asset: the page draws a "?" placeholder
(``图片素材缺失，已使用问号占位图``), the asset lands on disk a minute later, and the placeholder is
what every subsequent request gets.

honor and the profile modules already stat their assets into the key. These tests pin the mechanism
that generalises it, and pin that the three keys which lacked it now carry it.
"""

from __future__ import annotations

import inspect
from pathlib import Path

from PIL import Image

from src.sekai.base.utils import build_rendered_image_cache_key, collect_asset_signatures


def _png(path: Path, colour: tuple[int, int, int, int], size: tuple[int, int] = (8, 8)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    # JPEG has no alpha channel; everything else here keeps one.
    mode = "RGB" if path.suffix.lower() in (".jpg", ".jpeg") else "RGBA"
    Image.new(mode, size, colour[:3] if mode == "RGB" else colour).save(path)
    return path


def test_a_replaced_asset_changes_the_key(tmp_path):
    """The regression, in one assertion: same request, different bytes on disk, different key."""
    _png(tmp_path / "card.png", (0, 0, 255, 255))
    material = {"cards": [{"thumbnail": "card.png"}], "title": "box"}

    before = build_rendered_image_cache_key(
        "card_box", material, asset_signatures=collect_asset_signatures(tmp_path, material)
    )
    _png(tmp_path / "card.png", (255, 0, 0, 255))  # same path, same size, different pixels
    after = build_rendered_image_cache_key(
        "card_box", material, asset_signatures=collect_asset_signatures(tmp_path, material)
    )

    assert before != after, "the asset was replaced on disk and the cache key did not move"


def test_an_untouched_asset_keeps_the_key_stable(tmp_path):
    """The other half: if nothing changed, the key must not move, or the cache never hits."""
    _png(tmp_path / "card.png", (0, 0, 255, 255))
    material = {"cards": [{"thumbnail": "card.png"}]}

    keys = {
        build_rendered_image_cache_key(
            "card_box", material, asset_signatures=collect_asset_signatures(tmp_path, material)
        )
        for _ in range(3)
    }
    assert len(keys) == 1


def test_an_asset_that_appears_later_changes_the_key(tmp_path):
    """The placeholder case. A missing asset must be recorded as missing, not silently skipped --
    otherwise the "?" placeholder render is cached under the same key as the real one."""
    material = {"cards": [{"thumbnail": "late.png"}]}

    missing = collect_asset_signatures(tmp_path, material)
    assert missing["late.png"]["missing"] is True
    key_missing = build_rendered_image_cache_key("card_box", material, asset_signatures=missing)

    _png(tmp_path / "late.png", (0, 255, 0, 255))
    key_present = build_rendered_image_cache_key(
        "card_box", material, asset_signatures=collect_asset_signatures(tmp_path, material)
    )

    assert key_missing != key_present, "the placeholder render and the real render share a cache key"


def test_every_asset_path_in_the_material_is_stat_ed(tmp_path):
    """Walking the material beats hand-listing the fields: honor names its fourteen asset paths one
    by one, which is correct until someone adds a fifteenth. Nested lists and dicts must be reached."""
    _png(tmp_path / "a.png", (1, 2, 3, 255))
    _png(tmp_path / "nested" / "b.jpg", (4, 5, 6, 255))
    _png(tmp_path / "c.webp", (7, 8, 9, 255))
    material = {
        "bg": "a.png",
        "rows": [{"icons": ["nested/b.jpg"]}, {"icons": []}],
        "deep": {"deeper": {"deepest": "c.webp"}},
        "not_an_asset": "card_box",
        "number": 7,
    }

    sigs = collect_asset_signatures(tmp_path, material)

    assert set(sigs) == {"a.png", "nested/b.jpg", "c.webp"}
    assert all(s["mtime_ns"] > 0 for s in sigs.values())


def test_the_key_that_lacked_signatures_now_carries_them():
    """event_list_entry keyed on the request alone.

    card/box and card/list had the same hole and no longer have a key at all: their page caches were
    removed, because the page bakes in the wall clock (the ``DT:`` footer and the 未上线 badge) and a
    key honest about that could never hit. See test_card_pages_are_not_cached below."""
    from src.sekai.event import drawer as event_drawer

    source = inspect.getsource(event_drawer._build_event_list_entry_cache_key)
    assert "collect_asset_signatures(" in source
    assert "asset_signatures=asset_signatures" in source, (
        "the event_list_entry cache key is built from the request alone — an asset replaced on disk "
        "will keep serving the old image until the entry expires"
    )
    # The request path signs after fetching cold mirror keys, so its first key is the one later requests build.
    assert "fetch_and_collect_asset_signatures(" in inspect.getsource(event_drawer._get_event_list_entry_canvas)


def test_card_pages_are_not_cached():
    """The card pages must not grow a page-level cache back.

    Both bake the wall clock into their pixels -- ``add_request_watermark`` stamps a ``DT:``
    timestamp, and the 未上线 badge is decided by ``request_now()`` against each card's release_at.
    Reproduced when they were cached: two requests differing only in ``dt`` shared a key and the
    second was served the first one's footer; and a card that had gone live an hour earlier still
    rendered 未上线 out of the cache. A key honest about the clock cannot hit (``dt`` is millisecond
    wall-clock), so there is nothing to cache here -- not a key to fix."""
    from src.sekai.card import drawer as card_drawer

    source = inspect.getsource(card_drawer)
    for forbidden in ("get_skia_payload_cached", "put_skia_payload_cache", "get_composed_image_cached"):
        assert forbidden not in source, (
            f"card/drawer.py uses {forbidden} again — the card pages render the wall clock, so a "
            "cache hit serves someone else's timestamp and a stale 未上线 badge"
        )


def test_the_key_carries_a_fingerprint_of_the_drawing_code():
    """The composed cache's L2 lives on disk, and in Docker ``data/`` is a MOUNTED VOLUME — it
    outlives the container. Nothing in the key used to identify the code that drew the image, so a
    deploy that changed how a fragment is drawn left the new binary serving the old pixels off the
    volume for up to the 7-day TTL. Reproduced end-to-end: render, edit one colour constant in
    src/sekai/event/drawer.py, restart — the pre-change image came straight back."""
    from src.sekai.base import utils

    material = {"cards": ["a.png"]}
    before = utils.build_rendered_image_cache_key("event_list_entry", material)

    real = utils.renderer_code_fingerprint
    utils.renderer_code_fingerprint = lambda: "deadbeefdeadbeef"  # a different build of the code
    try:
        after = utils.build_rendered_image_cache_key("event_list_entry", material)
    finally:
        utils.renderer_code_fingerprint = real

    assert before != after, "the cache key does not move when the drawing code changes"
    assert utils.build_rendered_image_cache_key("event_list_entry", material) == before, (
        "the fingerprint must be stable for unchanged code, or nothing ever hits"
    )


def test_the_fingerprint_hashes_content_not_mtimes():
    """Rebuilding the image rewrites every mtime. If the fingerprint were mtime-based, every deploy
    would throw the whole disk cache away even when not one line changed."""
    import inspect

    from src.sekai.base import utils

    source = inspect.getsource(utils.renderer_code_fingerprint)
    assert "read_bytes()" in source
    assert "st_mtime" not in source


class _RevisionMirror:
    """Just enough of `AssetMirror` for `_resolve_asset_path` / `get_image_asset_signature`."""

    def __init__(self, base: Path, revision: str) -> None:
        from src.assets.keymap import AssetKeyMap

        self._base = base
        self._map = AssetKeyMap(mirror_dir="mirror", version=revision)
        self.version = revision
        self.mirror_root = base / "mirror"

    def local_path(self, logical):
        mapped = self._map.map(logical)
        return None if mapped is None else (self._base / mapped.mirror_rel, mapped)

    def ensure_local(self, logical):
        return None

    def last_miss_reason(self):
        return None


def test_a_mirror_revision_publish_keeps_untouched_assets_keys(tmp_path, monkeypatch):
    """Cloud publishes a new asset revision every few hours; the mirror links an untouched object into the
    new revision directory with the same mtime and size. Signing the revision directory made every
    fragment key change on each publish (production 2026-12-18: event/list hit rate 1-5%)."""
    import os

    from src.sekai.base import utils

    logical = "asset/jp-assets/startapp/thumbnail/chara/res001_no001_normal.png"
    old = _png(tmp_path / "mirror" / "rev-a" / logical.removeprefix("asset/"), (0, 0, 255, 255))
    stamp = old.stat().st_mtime_ns
    new = tmp_path / "mirror" / "rev-b" / logical.removeprefix("asset/")
    new.parent.mkdir(parents=True)
    os.link(old, new)  # `AssetMirror._carry`
    material = {"cards": [{"thumbnail": logical}], "static": "static.png"}
    _png(tmp_path / "static.png", (1, 2, 3, 255))

    def key(revision):
        monkeypatch.setattr(utils, "_asset_mirror", lambda: _RevisionMirror(tmp_path, revision))
        utils.clear_resolved_path_cache()
        signatures = collect_asset_signatures(tmp_path, material)
        return build_rendered_image_cache_key("event_list_entry", material, asset_signatures=signatures), signatures

    key_a, signatures = key("rev-a")
    assert signatures[logical]["resolved_path"] == "mirror:" + logical.removeprefix("asset/")
    assert signatures["static.png"]["resolved_path"] == str((tmp_path / "static.png").resolve())
    assert key("rev-b")[0] == key_a

    # A publish that DID touch the object (a re-upload stamps a new last-modified) still moves the key,
    # even with identical bytes; the conservative direction.
    new.unlink()
    new.write_bytes(old.read_bytes())
    os.utime(new, ns=(stamp + 1, stamp + 1))
    assert key("rev-b")[0] != key_a


def test_without_a_mirror_the_signed_path_is_the_file_path(tmp_path):
    from src.sekai.base.utils import get_image_asset_signature

    _png(tmp_path / "card.png", (0, 0, 255, 255))
    assert get_image_asset_signature(tmp_path, "card.png")["resolved_path"] == str((tmp_path / "card.png").resolve())
