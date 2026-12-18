"""Shared test fixtures.

The fonts are OFL/CC licensed and too large to vendor, so ``data/`` is gitignored and CI's
lint-test job runs with NO fonts at all (only the native-tests job downloads them). Any test whose
subject is real font metrics — text placement, the FreeType font cache, the startup font check — is
meaningless there: Pillow silently degrades to a 10px built-in bitmap face, and the test would
either fail or, worse, pass while measuring the wrong thing.

So such tests must be explicitly gated, not left to luck:

    def test_something(real_fonts): ...          # fixture: skips when the fonts are missing
"""

from __future__ import annotations

import os

import pytest

# The native background-tile pool is off by default (rust/.../triangle_cache.rs). The renderer reads this
# variable once, on the pool's first use in the process, so it is set here, before any test renders:
# tests/test_native_triangle_cache.py covers the pool enabled; its default-off test runs in a subprocess.
os.environ.setdefault("HARUKI_SKIA_BACKGROUND_CACHE_MB", "64")


def fonts_available() -> bool:
    """Whether the CONFIGURED fonts actually resolve to their font FILES.

    NOT `isinstance(font, FreeTypeFont)`: Pillow's load_default() fallback is a FreeTypeFont too
    (its bundled Aileron), so that would report every font as present even with an empty font dir.
    """
    from pathlib import Path

    from src.sekai.base.painter import get_font
    from src.settings import DEFAULT_BOLD_FONT, DEFAULT_FONT

    def resolved(name: str) -> bool:
        path = getattr(get_font(name, 20), "path", None)
        return isinstance(path, str) and Path(path).stem == Path(name).stem

    return all(resolved(name) for name in (DEFAULT_FONT, DEFAULT_BOLD_FONT))


@pytest.fixture
def real_fonts():
    """Skip a test that is only meaningful with the real fonts present."""
    if not fonts_available():
        pytest.skip("configured fonts are not installed (CI lint-test has no data/ fonts)")


@pytest.fixture
def memory_store():
    """A fresh `FakeObjectStore` (no opendal)."""
    from tests.storage_fakes import FakeObjectStore

    return FakeObjectStore()


@pytest.fixture
def opendal_memory_store():
    """An `OpendalObjectStore` over `opendal.AsyncOperator("memory")`; skips when the wheel is absent."""
    opendal = pytest.importorskip("opendal")
    from src.storage.opendal_store import OpendalObjectStore

    return OpendalObjectStore(opendal.AsyncOperator("memory"), name="memory", bucket="memory")


@pytest.fixture
def asset_mirror(tmp_path):
    """An `AssetMirror` over a `FakeObjectStore` rooted at `tmp_path`, installed via `set_asset_mirror`.

    The fake store is reachable as `asset_mirror.store_for("<region>")` (one shared store for every region).
    """
    from src.assets.mirror import AssetMirror, MirrorStats, set_asset_mirror
    from src.assets.version import StaticVersion
    from src.settings import AssetMirrorSettings
    from tests.storage_fakes import FakeObjectStore

    store = FakeObjectStore(bucket="pjsk-assets")
    mirror = AssetMirror(
        base_dir=tmp_path,
        settings=AssetMirrorSettings(),
        store_factory=lambda region: store,
        version_source=StaticVersion("v0"),
        stats=MirrorStats(),
    )
    set_asset_mirror(mirror)
    try:
        yield mirror
    finally:
        set_asset_mirror(None)
        mirror.close()


@pytest.fixture
def memory_index():
    """A fresh `FakeRenderIndex` (no asyncpg)."""
    from tests.storage_fakes import FakeRenderIndex

    return FakeRenderIndex()


@pytest.fixture
def artifact_runtime(memory_store, memory_index):
    """An enabled `ArtifactRuntime` over `memory_store` + `memory_index`, installed via `set_artifact_runtime`."""
    from src.artifact.runtime import set_artifact_runtime
    from src.artifact.stats import reset_artifact_stats
    from tests.storage_fakes import build_test_runtime

    reset_artifact_stats()
    runtime = build_test_runtime(store=memory_store, index=memory_index)
    set_artifact_runtime(runtime)
    try:
        yield runtime
    finally:
        set_artifact_runtime(None)
        reset_artifact_stats()
