"""Skia-vs-Pillow parity sweep over the real request payloads in ``out/parity-payloads/``.

Successor of the sprint-era ``out/skia-parity-sweep/`` tooling: same mechanism
(in-process Skia gates forced on, composed caches bypassed, per-endpoint diff
stats + side-by-side PNG), but driven by captured/generated request bodies covering 71
explicit cases (including four synthetic branch fixtures) produced by ``scripts/parity_payloads/`` (all captured bodies
are pre-validated against the drawing pydantic models).

This is a CORRECTNESS gate and nothing else. It does not time anything (see run_case), and it
renders with the caches OFF (``bypass_caches()``) — so it cannot see a cache that serves a wrong
image either. Those are ``scripts/skia_bench.py`` and ``scripts/skia_warm_parity.py``.

For every payload the harness:
    pil     = await compose_X_image(req)            # Pillow ground truth
    payload = await try_render_X_payload(req)       # Skia shadow-layer path
    diff(pil, decode(payload)) -> mean/max/p99/p999 ; save <name>_sbs.png

Result rows: {endpoint, status, size_*, mean, max, p99, p999, sbs, note?, error?}.
No timings: this is a correctness gate, and the ones it used to print were misleading
in both directions at once (see run_case). Benchmarking is scripts/skia_bench.py.
Statuses: ok / over-budget / size-mismatch / skia-none /
pillow-only / pillow-none / pillow-error / skia-error / build-error /
harness-error / skipped / no-payload.
(``over-budget``: a Case whose skia-vs-pillow diff exceeds its explicit
``budget=(mean, p99)`` ceiling; counts as a failure.)

Known deviations (not failures in the default development mode):
- ``mysekai_*`` (except housing-competition, shop, bulk-harvest, blueprint-term): needs the gitignored
  ``src/sekai/mysekai/drawer.real.py``; the whole domain is ``skipped`` when absent.

``--strict`` is the public Pillow-removal gate. Required cases accept only ``ok`` rows and
need complete case/budget/result coverage with no unmapped fixtures. Every required pixel-passing
case must also render in a fresh subprocess that rejects all Pillow imports; native fallback
or a missing native render is a failure. Proprietary MySekai and uncaptured symbol/stamps rows
are diagnostic only; migration is checked separately and does not determine public release acceptance.
A second fresh service check exercises the same request through FastAPI startup, ASGI routing and shutdown,
guarding spawned workers too.

CAVEAT: when local ``data/`` assets are incomplete, absolute pixel diffs mix
genuine renderer drift with missing-asset artifacts. Treat the numbers as
layout/structure parity indicators, not photometric truth.

Run (repo root):
    uv run python scripts/skia_parity_sweep.py [--only name1,name2] [--out-dir out/parity-sweep-real]
    uv run python scripts/skia_parity_sweep.py --strict [--out-dir out/parity-sweep-real]
"""

from __future__ import annotations

import os

# Pin the background's clock. The triangle SCATTER is deterministic (base/triangle_bg.py seeds off
# the whole hour), but the palette still follows the fractional hour by design — so Pillow and Skia,
# which each read the clock on their own, would otherwise render very slightly different colours,
# and two sweeps seconds apart would not agree with each other either. Same value the legacy
# baseline harness pins.
os.environ.setdefault("HARUKI_BG_TEST_HOUR", "12.0")

# Only the cold CLI disables glyph caches. Warm parity imports this module for
# its case catalog and must keep them enabled. Set these before settings/native
# imports: the Python pools and Rust cache configuration are initialized once.
if __name__ == "__main__":
    os.environ["HARUKI_SKIA_TEXT_MASK_CACHE_MB"] = "0"
    os.environ["HARUKI_DRAWING__CUSTOM_PROFILE_GLYPH_CACHE_SIZE"] = "0"

import argparse
import asyncio
from collections import Counter
from dataclasses import dataclass
import importlib
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import sys
import traceback

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import numpy as np
from PIL import Image, ImageChops

from scripts.parity_payloads.retirement_fixture_contract import validate_retirement_branch
from scripts.skia_no_pillow import PRIVATE_DRAWER_FILES, run_clean_case
from scripts.skia_parity_budgets import PARITY_BUDGETS
from scripts.skia_service_no_pillow import run_service_case
from src.core.path_safety import resolve_cli_path
from src.settings import settings

PAYLOAD_DIR = REPO_ROOT / "out" / "parity-payloads"
DEFAULT_OUT_DIR = REPO_ROOT / "out" / "parity-sweep-real"
SAVE_IMAGES = False  # CLI-only output option; preserve raw RGBA references for HTTP/release checks.

# Sentinel drawer modules: resolved at runtime from the gitignored private implementations
# (PRIVATE_DRAWER_FILES); the public modules at those paths are placeholder stubs.
MYSEKAI_REAL = "mysekai-real"  # drawer.real.py
MYSEKAI_CONTENT_REAL = "mysekai-content-real"  # content_drawer.real.py: shop, bulk harvest, blueprint term
MYSEKAI_DIR = REPO_ROOT / "src" / "sekai" / "mysekai"
CUSTOM_PROFILE_DRAWER = "src.sekai.profile.custom_profile.drawer"

# Every cache getter a drawer module may consult before rebuilding. All are
# monkeypatched to return None so both paths are actually exercised and the
# both rendering paths are actually exercised (composed LRU, disk cache, Skia payload cache).
_CACHE_GETTERS = ("get_composed_image_cached", "get_composed_image_disk_cached", "get_skia_payload_cached")

_KNOWN_BLOCKED_PREFIX = "known-blocked"

# Statuses that remain expected/benign in the default development mode. Strict
# release mode accepts only "ok".
_OK_STATUSES = {"ok", "pillow-only", "skipped", "no-payload"}


@dataclass(frozen=True)
class Case:
    """One payload -> (request model, Pillow compose, Skia try_render) binding."""

    name: str
    drawer: str
    compose: str
    model_module: str
    model_cls: str
    try_render: str | None
    try_render_module: str | None = None  # defaults to `drawer`
    is_list: bool = False
    route_watermark: bool = False  # the route appends a raster watermark footer after compose
    note: str | None = None
    budget: tuple[float, float] | None = None  # None is tolerated only outside --strict.
    release_required: bool = True  # Proprietary MySekai is migrated/audited separately, per release scope.

    @property
    def private_file(self) -> str | None:
        """The gitignored implementation this case renders through, or None for a public drawer."""
        return PRIVATE_DRAWER_FILES.get(self.drawer)


def _case(
    name: str,
    domain: str,
    stem: str,
    model_cls: str,
    *,
    try_render: str | None = "",
    try_render_module: str | None = None,
    drawer: str | None = None,
    is_list: bool = False,
    route_watermark: bool = False,
    note: str | None = None,
    release_required: bool = True,
) -> Case:
    return Case(
        name=name,
        drawer=drawer or f"src.sekai.{domain}.drawer",
        compose=f"compose_{stem}_image",
        model_module=f"src.sekai.{domain}.model",
        model_cls=model_cls,
        try_render=f"try_render_{stem}_payload" if try_render == "" else try_render,
        try_render_module=try_render_module,
        is_list=is_list,
        route_watermark=route_watermark,
        note=note,
        budget=PARITY_BUDGETS.get(name),
        release_required=release_required and drawer not in PRIVATE_DRAWER_FILES,
    )


CASES: tuple[Case, ...] = (
    # ---- card ----
    _case("card_detail", "card", "card_detail", "CardDetailRequest"),
    _case("card_list", "card", "card_list", "CardListRequest"),
    _case("card_box", "card", "box", "CardBoxRequest", try_render="try_render_box_payload"),
    # ---- chart (crate renders the chart body; the watermark shell is the migrated part) ----
    _case("chart", "chart", "music_chart", "GenerateMusicChartRequest"),
    # ---- costume ----
    _case("costume_list", "costume", "costume_list", "CostumeListRequest"),
    _case("costume_detail", "costume", "costume_detail", "CostumeDetailRequest"),
    _case(
        "costume_detail_preview", "costume", "costume_detail", "CostumeDetailRequest", note="Synthetic preview branch"
    ),
    _case(
        "costume_detail_preview_webp",
        "costume",
        "costume_detail",
        "CostumeDetailRequest",
        note="Synthetic WebP preview branch",
    ),
    # ---- deck (direct in-process call, no heavy worker) ----
    _case("deck_recommend", "deck", "deck_recommend", "DeckRequest"),
    # ---- education ----
    _case("education_challenge_live", "education", "challenge_live_detail", "ChallengeLiveDetailsRequest"),
    _case("education_power_bonus", "education", "power_bonus_detail", "PowerBonusDetailRequest"),
    _case("education_area_item", "education", "area_item_upgrade_materials", "AreaItemUpgradeMaterialsRequest"),
    _case("education_bonds", "education", "bonds", "BondsRequest"),
    _case("education_leader_count", "education", "leader_count", "LeaderCountRequest"),
    _case(
        "education_character_mission_overview",
        "education",
        "character_mission_overview",
        "CharacterMissionOverviewRequest",
    ),
    _case("education_character_mission_all", "education", "character_mission_all", "CharacterMissionAllRequest"),
    # ---- event (event_planner delegates to the deck path internally) ----
    _case("event_list", "event", "event_list", "EventListRequest"),
    _case("event_detail", "event", "event_detail", "EventDetailRequest"),
    _case("event_record", "event", "event_record", "EventRecordRequest"),
    _case("event_planner", "event", "event_planner", "EventPlannerRequest"),
    # ---- gacha ----
    _case("gacha_list", "gacha", "gacha_list", "GachaListRequest"),
    _case("gacha_detail", "gacha", "gacha_detail", "GachaDetailRequest"),
    _case("gacha_list_missing_assets", "gacha", "gacha_list", "GachaListRequest", note="Missing logo/banner branch"),
    _case(
        "gacha_detail_missing_assets",
        "gacha",
        "gacha_detail",
        "GachaDetailRequest",
        note="Missing detail assets branch",
    ),
    # ---- honor (migrated via IRBuilder scene + group alpha-mask; variants cover branches).
    # The /honor route rasters its watermark footer AFTER compose, so the harness applies the
    # same footer to the Pillow side (route_watermark) for full-image parity with the payload.
    _case("honor", "honor", "full_honor", "HonorRequest", route_watermark=True),
    _case("honor_bonds", "honor", "full_honor", "HonorRequest", route_watermark=True),
    _case("honor_birthday", "honor", "full_honor", "HonorRequest", route_watermark=True),
    _case("honor_fcap", "honor", "full_honor", "HonorRequest", route_watermark=True),
    # ---- inventory ----
    _case("inventory_list", "inventory", "inventory_list", "InventoryListRequest"),
    # ---- misc (chara_birthday is a direct in-process call, no heavy worker) ----
    _case("misc_alias_list", "misc", "alias_list", "AliasListRequest"),
    _case("misc_alias_list_character", "misc", "alias_list", "AliasListRequest"),
    _case("misc_chara_birthday", "misc", "chara_birthday", "CharaBirthdayRequest"),
    _case("help_render", "misc", "command_help", "CommandHelpRenderRequest"),
    # ---- music ----
    _case("music_detail", "music", "music_detail", "MusicDetailRequest"),
    _case("music_brief_list", "music", "music_brief_list", "MusicBriefListRequest"),
    _case("music_list", "music", "music_list", "MusicListRequest"),
    _case("music_progress", "music", "play_progress", "PlayProgressRequest"),
    _case("music_rewards_detail", "music", "detail_music_rewards", "DetailMusicRewardsRequest"),
    _case("music_rewards_basic", "music", "basic_music_rewards", "BasicMusicRewardsRequest"),
    # ---- mysekai (private drawer.real.py / content_drawer.real.py; housing-competition is public) ----
    _case("mysekai_resource", "mysekai", "mysekai_resource", "MysekaiResourceRequest", drawer=MYSEKAI_REAL),
    _case("mysekai_map", "mysekai", "mysekai_msr_map", "MysekaiMsrMapRequest", drawer=MYSEKAI_REAL),
    _case("mysekai_map_multi", "mysekai", "mysekai_msr_map", "MysekaiMsrMapRequest", drawer=MYSEKAI_REAL),
    _case("mysekai_fixture_list", "mysekai", "mysekai_fixture_list", "MysekaiFixtureListRequest", drawer=MYSEKAI_REAL),
    _case(
        "mysekai_fixture_detail",
        "mysekai",
        "mysekai_fixture_detail",
        "MysekaiFixtureDetailRequest",
        drawer=MYSEKAI_REAL,
        is_list=True,  # request body is a JSON array -> list[MysekaiFixtureDetailRequest]
    ),
    _case("mysekai_door_upgrade", "mysekai", "mysekai_door_upgrade", "MysekaiDoorUpgradeRequest", drawer=MYSEKAI_REAL),
    _case("mysekai_music_record", "mysekai", "mysekai_musicrecord", "MysekaiMusicrecordRequest", drawer=MYSEKAI_REAL),
    _case("mysekai_talk_list", "mysekai", "mysekai_talk_list", "MysekaiTalkListRequest", drawer=MYSEKAI_REAL),
    _case(
        "mysekai_housing_competition",
        "mysekai",
        "mysekai_housing_competition",
        "MysekaiHousingCompetitionRequest",
        drawer="src.sekai.mysekai.housing_drawer",
    ),
    Case(
        name="mysekai_convert_recipes",
        drawer="src.sekai.mysekai.convert_drawer",
        compose="compose_mysekai_convert_recipes_image",
        model_module="src.sekai.mysekai.convert_model",
        model_cls="MysekaiConvertRecipesRequest",
        try_render="try_render_mysekai_convert_recipes_payload",
        budget=PARITY_BUDGETS.get("mysekai_convert_recipes"),
    ),
    # JP 7.0.0 views (private content_drawer.real.py): shop / bulk harvest / blueprint term tabs.
    _case("mysekai_shop", "mysekai", "mysekai_shop", "MysekaiShopRequest", drawer=MYSEKAI_CONTENT_REAL),
    _case(
        "mysekai_bulk_harvest",
        "mysekai",
        "mysekai_bulk_harvest",
        "MysekaiBulkHarvestRequest",
        drawer=MYSEKAI_CONTENT_REAL,
    ),
    _case(
        "mysekai_blueprint_term",
        "mysekai",
        "mysekai_blueprint_term",
        "MysekaiBlueprintTermRequest",
        drawer=MYSEKAI_CONTENT_REAL,
    ),
    # ---- profile ----
    _case("profile", "profile", "profile", "ProfileRequest"),
    _case("profile_info_panel", "profile", "info_panel", "ProfileCardRequest"),
    # ---- custom profile (progressive native scene; visible missing/unresolved content declines
    #      the whole scene before Rust, and native_metrics distinguishes pure from hybrid).
    #      Payloads are built by scripts/parity_payloads/gen_custom_profile.py from a real profile response
    #      (response.json) + local masterdata: the Cloud-inlined `resources` index is masterdata
    #      by other names plus derived asset paths, and the generated fixtures render
    #      byte-identical to the masterdata-mode CLI baseline (verified max_diff=0). The symbol
    #      and stamps variants await a captured card that uses them (debug dump hook). ----
    _case(
        "custom_profile_card",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer=CUSTOM_PROFILE_DRAWER,
        try_render_module="src.sekai.profile.custom_profile.skia",
        # Static assets and SDF shapes lower without Pillow pixels; still-unmigrated prefab/text
        # layers use bounded mem rasters. Transparent UnityImage resampling and rotated content
        # use the shared custom-profile budget in skia_parity_budgets.py.
    ),
    _case(
        "custom_profile_card_collections",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer=CUSTOM_PROFILE_DRAWER,
        try_render_module="src.sekai.profile.custom_profile.skia",
    ),
    _case(
        "custom_profile_card_outlined_text",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer="src.sekai.profile.custom_profile.drawer",
        try_render_module="src.sekai.profile.custom_profile.skia",
        note="Outlined TMP branch derived from the captured profile; native SDF layer",
    ),
    _case(
        "custom_profile_card_decorative_text",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer="src.sekai.profile.custom_profile.drawer",
        try_render_module="src.sekai.profile.custom_profile.skia",
        note="Derived decorative TMP field warp with rotation and nonuniform scale",
    ),
    _case(
        "custom_profile_card_static_text",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer="src.sekai.profile.custom_profile.drawer",
        try_render_module="src.sekai.profile.custom_profile.skia",
        note="Derived outlined TMP text using an extracted static atlas",
    ),
    _case(
        "custom_profile_card_rotated_characters",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer="src.sekai.profile.custom_profile.drawer",
        try_render_module="src.sekai.profile.custom_profile.skia",
        note="Derived TMP per-character rotation after SDF shading",
    ),
    _case(
        "custom_profile_card_rotated_decorative",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer="src.sekai.profile.custom_profile.drawer",
        try_render_module="src.sekai.profile.custom_profile.skia",
        note="Derived decorative TMP text with per-character and object rotation",
    ),
    _case(
        "custom_profile_card_font_fallback",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer="src.sekai.profile.custom_profile.drawer",
        try_render_module="src.sekai.profile.custom_profile.skia",
        note="Derived TMP missing/invisible glyph metrics fallback",
    ),
    _case(
        "custom_profile_card_static_missing_glyphs",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer="src.sekai.profile.custom_profile.drawer",
        try_render_module="src.sekai.profile.custom_profile.skia",
        note="Derived static EB missing glyphs with native float32 SDF shading",
    ),
    _case(
        "custom_profile_card_honor_deck_resized",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer="src.sekai.profile.custom_profile.drawer",
        try_render_module="src.sekai.profile.custom_profile.skia",
        note="Captured HonorDeck badges swapped across main/sub slots, requiring Lanczos up/downscaling",
    ),
    _case(
        "custom_profile_card_symbol",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer=CUSTOM_PROFILE_DRAWER,
        try_render=None,
        release_required=False,  # User excludes these uncaptured branches from release acceptance.
    ),
    _case(
        "custom_profile_card_stamps",
        "profile",
        "custom_profile_card",
        "CustomProfileCardRenderRequest",
        drawer=CUSTOM_PROFILE_DRAWER,
        try_render=None,
        release_required=False,  # User excludes these uncaptured branches from release acceptance.
    ),
    # ---- score ----
    _case("score_control", "score", "score_control", "ScoreControlRequest"),
    _case("score_custom_room", "score", "custom_room_score_control", "CustomRoomScoreRequest"),
    _case("score_music_meta", "score", "music_meta", "MusicMetaRequest", is_list=True),
    _case("score_music_board", "score", "music_board", "MusicBoardRequest"),
    # ---- sk (csb build returns (canvas, scale); handled inside compose/try_render) ----
    _case("sk_line", "sk", "skl", "SklRequest"),
    _case("sk_line_predict", "sk", "skl", "SklRequest"),
    _case("sk_query", "sk", "sk", "SKRequest"),
    _case("sk_check_room", "sk", "cf", "CFRequest"),
    _case("sk_check_room_multi", "sk", "cf", "CFRequest"),
    # layout=rich: ranking rows with leader thumbnail, honor plates and the horizontal player frame
    _case("sk_query_rich", "sk", "sk", "SKRequest"),
    _case("sk_check_room_rich", "sk", "cf", "CFRequest"),
    _case("sk_check_room_multi_rich", "sk", "cf", "CFRequest"),
    _case("sk_csb", "sk", "csb", "CSBRequest"),
    _case("sk_csb_large", "sk", "csb", "CSBRequest"),
    _case("sk_csb_rich", "sk", "csb", "CSBRequest"),
    _case("sk_speed", "sk", "sks", "SpeedRequest"),
    _case("sk_speed_daily", "sk", "sks", "SpeedRequest"),
    _case("sk_player_trace", "sk", "player_trace", "PlayerTraceRequest"),
    _case("sk_player_trace_rich", "sk", "player_trace", "PlayerTraceRequest"),
    _case("sk_rank_trace", "sk", "rank_trace", "RankTraceRequest"),
    _case("sk_winrate", "sk", "winrate_predict", "WinRateRequest"),
    # ---- stamp ----
    _case("stamp_list", "stamp", "stamp_list", "StampListRequest", try_render="try_render_stamp_payload"),
    # ---- vlive ----
    _case("vlive_list", "vlive", "vlive_list", "VLiveListRequest"),
    _case("vlive_detail", "vlive", "vlive_detail", "VLiveDetailRequest"),
)


# ---------------------------------------------------------------------------
# Setup / cache bypass (mechanism inherited from out/skia-parity-sweep/_sweep_common.py)
# ---------------------------------------------------------------------------


def setup() -> None:
    """Disable the process pool and force every Skia gate on. Call once at start."""
    for flag in ("use_skia_plot",):
        if hasattr(settings.drawing, flag):
            setattr(settings.drawing, flag, True)


def bypass_caches(*modules) -> None:
    """Neutralize every composed/disk/Skia-payload cache getter on the given modules
    so compose() and try_render() always rebuild instead of masking output drift."""
    from src.sekai.skia_renderer import fragment_cache

    fragment_cache.get_native_fragment_cached = lambda _key, **_kwargs: None
    for mod in modules:
        if mod is None:
            continue
        for attr in _CACHE_GETTERS:
            if hasattr(mod, attr):
                setattr(mod, attr, lambda *a, **k: None)


# ---------------------------------------------------------------------------
# Diff / side-by-side helpers
# ---------------------------------------------------------------------------


def _to_rgb(img: Image.Image) -> Image.Image:
    return img.convert("RGB") if img.mode != "RGB" else img


def _diff_stats(a: Image.Image, b: Image.Image) -> dict:
    a_raw, b_raw = a, b
    a, b = _to_rgb(a), _to_rgb(b)
    if a.size != b.size:
        return {"size_match": False, "size_pil": list(a.size), "size_skia": list(b.size)}
    d = np.asarray(ImageChops.difference(a, b), dtype=np.float32)
    stats = {
        "size_match": True,
        "size_pil": list(a.size),
        "size_skia": list(b.size),
        "mean": round(float(d.mean()), 3),
        "max": round(float(d.max()), 1),
        "p99": round(float(np.percentile(d, 99)), 1),
        "p999": round(float(np.percentile(d, 99.9)), 1),
    }
    # Supplemental alpha-plane diff, only when BOTH sides actually carry an alpha channel.
    # The RGB keys above are computed exactly as before (over the RGB conversion).
    if "A" in a_raw.getbands() and "A" in b_raw.getbands():
        alpha_a = np.asarray(a_raw.convert("RGBA").getchannel("A"), dtype=np.float32)
        alpha_b = np.asarray(b_raw.convert("RGBA").getchannel("A"), dtype=np.float32)
        da = np.abs(alpha_a - alpha_b)
        stats["alpha_mean"] = round(float(da.mean()), 3)
        stats["alpha_max"] = round(float(da.max()), 1)
    return stats


def _save_sbs(out_dir: Path, name: str, pil: Image.Image, skia: Image.Image) -> str:
    if SAVE_IMAGES:
        # The RGB preview below cannot prove alpha parity. Keep both complete decoded rasters
        # before converting either to RGB, including RGB values under transparent pixels.
        pil.convert("RGBA").save(out_dir / f"{name}_reference.png")
        skia.convert("RGBA").save(out_dir / f"{name}_native.png")
    pil, skia = _to_rgb(pil), _to_rgb(skia)
    w = max(pil.width, skia.width)
    h = max(pil.height, skia.height)
    sbs = Image.new("RGB", (w * 2 + 10, h), (40, 40, 40))
    sbs.paste(pil, (0, 0))
    sbs.paste(skia, (w + 10, 0))
    path = out_dir / f"{name}_sbs.png"
    sbs.save(path)
    return path.name


# ---------------------------------------------------------------------------
# Payload / model / module resolution
# ---------------------------------------------------------------------------


def _load_payload(name: str):
    path = PAYLOAD_DIR / f"{name}.json"
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _build_model(model_cls, raw, is_list: bool):
    if is_list:
        items = raw if isinstance(raw, list) else [raw]
        return [model_cls.model_validate(item) for item in items]
    if isinstance(raw, list):  # single-model endpoint dumped as a 1-element list
        raw = raw[0]
    return model_cls.model_validate(raw)


def _load_private_drawer(sentinel: str):
    """Load a proprietary ``*.real.py`` drawer under the real package name so its
    relative imports (``from .model import ...``) resolve. Returns None when absent."""
    filename = PRIVATE_DRAWER_FILES[sentinel]
    path = MYSEKAI_DIR / filename
    if not path.exists():
        return None
    mod_name = f"src.sekai.mysekai._{filename.removesuffix('.real.py')}_real_parity"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "src.sekai.mysekai"
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_mysekai_real():
    """drawer.real.py, the original private MySekai views. Returns None when absent."""
    return _load_private_drawer(MYSEKAI_REAL)


def _private_drawer_absent(case: Case, mysekai_real) -> bool:
    """Whether the case renders through a private implementation that is not available locally.

    ``mysekai_real`` is drawer.real.py as the caller loaded it once (None when absent or broken)."""
    if case.drawer == MYSEKAI_REAL:
        return mysekai_real is None
    return case.private_file is not None and not (MYSEKAI_DIR / case.private_file).exists()


def _resolve_drawer(case: Case, mysekai_real):
    """The module a case renders through: a private ``*.real.py`` or an importable public drawer."""
    if case.drawer == MYSEKAI_REAL:
        return mysekai_real
    if case.private_file is not None:
        return _load_private_drawer(case.drawer)
    return importlib.import_module(case.drawer)


# ---------------------------------------------------------------------------
# Case runner
# ---------------------------------------------------------------------------


async def run_case(case: Case, req, compose, try_render, out_dir: Path) -> dict:
    """Run one endpoint through both rendering paths and return its parity row."""
    row: dict = {"endpoint": case.name}
    if case.note:
        row["note"] = case.note

    # Pillow ground truth (plus the route's raster watermark footer where the route adds one,
    # so both sides compare as the full route output)
    #
    # NO TIMING HERE. This used to record elapsed_pillow / elapsed_skia and they misled everyone who
    # read them, in two directions at once:
    #   * Pillow renders FIRST and this sweep does not bypass the image/thumb/resize decode caches,
    #     so Pillow paid every cold decode and Skia inherited a warm cache -- mysekai_music_record
    #     read as 10.39x when it is really 1.12x.
    #   * compose() returns a PIL.Image and try_render() returns ENCODED bytes, so Skia was charged
    #     for the PNG encode and Pillow was not -- which invented six "Skia is slower" endpoints
    #     that do not exist (mysekai_map: pillow spends 110 ms encoding what Skia encodes in 14 ms).
    # A correctness gate renders each case once; an honest benchmark needs warm-up, repetition and a
    # min-of-N. Those are different jobs. Benchmarking lives in scripts/skia_bench.py.
    try:
        pil = await compose(req)
        if pil is not None and case.route_watermark:
            from src.sekai.base.draw import add_request_watermark_to_image

            pil = await add_request_watermark_to_image(pil, req)
    except Exception as exc:
        row["status"] = "pillow-error"
        row["error"] = f"{type(exc).__name__}: {exc}"
        row["trace"] = traceback.format_exc(limit=4)
        return row
    if pil is None:
        row["status"] = "pillow-none"
        return row
    row["size_pil"] = list(_to_rgb(pil).size)

    # Skia shadow-layer path (absent for pillow-only endpoints such as honor)
    if try_render is None:
        row["status"] = "pillow-only"
        pillow_png = out_dir / f"{case.name}_pillow.png"
        _to_rgb(pil).save(pillow_png)
        row["pillow_png"] = pillow_png.name
        return row
    try:
        payload = await try_render(req)
    except Exception as exc:
        row["status"] = "skia-error"
        row["error"] = f"{type(exc).__name__}: {exc}"
        row["trace"] = traceback.format_exc(limit=6)
        return row
    if payload is None:
        row["status"] = "skia-none"  # gate off / unsupported op / known-blocked fence
        return row

    skia = Image.open(BytesIO(payload.image_bytes))
    stats = _diff_stats(pil, skia)
    row.update(stats)
    row["status"] = "ok" if stats.get("size_match") else "size-mismatch"
    if row["status"] == "ok" and case.budget is not None:
        mean_budget, p99_budget = case.budget
        if stats["mean"] > mean_budget or stats["p99"] > p99_budget:
            row["status"] = "over-budget"
            row["budget"] = [mean_budget, p99_budget]
            row["error"] = (
                f"diff over budget: mean {stats['mean']} (budget {mean_budget}), "
                f"p99 {stats['p99']} (budget {p99_budget})"
            )
    row["sbs"] = _save_sbs(out_dir, case.name, pil, skia)
    if SAVE_IMAGES:
        row["reference_png"] = f"{case.name}_reference.png"
        row["native_png"] = f"{case.name}_native.png"
    return row


async def _run_one(case: Case, mysekai_real, out_dir: Path) -> dict:
    raw = _load_payload(case.name)
    if raw is None:
        return {"endpoint": case.name, "status": "no-payload"}
    if _private_drawer_absent(case, mysekai_real):
        return {"endpoint": case.name, "status": "skipped", "note": f"{case.private_file} not present locally"}
    try:
        validate_retirement_branch(case.name, raw)
        drawer = _resolve_drawer(case, mysekai_real)
        tr_mod = importlib.import_module(case.try_render_module) if case.try_render_module else drawer
        bypass_caches(drawer, tr_mod)
        compose = getattr(drawer, case.compose)
        try_render = getattr(tr_mod, case.try_render) if case.try_render else None
        model_cls = getattr(importlib.import_module(case.model_module), case.model_cls)
        req = _build_model(model_cls, raw, case.is_list)
    except Exception as exc:
        return {
            "endpoint": case.name,
            "status": "build-error",
            "error": f"{type(exc).__name__}: {exc}",
            "trace": traceback.format_exc(limit=4),
        }
    try:
        return await run_case(case, req, compose, try_render, out_dir)
    except Exception as exc:
        return {
            "endpoint": case.name,
            "status": "harness-error",
            "error": f"{type(exc).__name__}: {exc}",
            "trace": traceback.format_exc(limit=6),
        }


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def _is_failure(row: dict, *, strict: bool = False) -> bool:
    status = row.get("status", "")
    if strict:
        # Trust the registered Case, not a report row that could incorrectly mark itself optional.
        case = next((case for case in CASES if case.name == row.get("endpoint")), None)
        if case is not None and not case.release_required:
            return False
        return (
            status != "ok"
            or row.get("no_pillow", {}).get("status") != "ok"
            or row.get("service_no_pillow", {}).get("status") != "ok"
        )
    if status in _OK_STATUSES:
        return False
    if status == "skia-none" and str(row.get("note", "")).startswith(_KNOWN_BLOCKED_PREFIX):
        return False
    return True


def _strict_gate_issues(rows: list[dict], fixture_names: set[str], only: set[str] | None) -> list[str]:
    """Return Pillow-removal coverage problems that are not represented by a row status."""
    issues: list[str] = []
    case_names = [case.name for case in CASES]
    case_name_set = set(case_names)
    required_names = {case.name for case in CASES if case.release_required}
    duplicate_cases = sorted(name for name, count in Counter(case_names).items() if count > 1)
    if duplicate_cases:
        issues.append(f"duplicate CASES entries: {duplicate_cases}")

    missing_budget_entries = sorted(required_names - PARITY_BUDGETS.keys())
    missing_budget_bindings = sorted(case.name for case in CASES if case.release_required and case.budget is None)
    missing_budgets = sorted(set(missing_budget_entries) | set(missing_budget_bindings))
    if missing_budgets:
        issues.append(f"CASES without explicit parity budgets: {missing_budgets}")

    unused_budgets = sorted(PARITY_BUDGETS.keys() - case_name_set)
    if unused_budgets:
        issues.append(f"parity budgets without CASES entries: {unused_budgets}")

    unmapped_fixtures = sorted(fixture_names - case_name_set)
    if unmapped_fixtures:
        issues.append(f"fixtures without CASES mappings: {unmapped_fixtures}")

    if only is not None:
        issues.append("--strict requires the full sweep; --only is a development-mode option")

    row_names = [str(row.get("endpoint", "")) for row in rows]
    duplicate_rows = sorted(name for name, count in Counter(row_names).items() if count > 1)
    if duplicate_rows:
        issues.append(f"duplicate result rows: {duplicate_rows}")
    missing_rows = sorted(required_names - set(row_names))
    if missing_rows:
        issues.append(f"CASES without result rows: {missing_rows}")
    unexpected_rows = sorted(set(row_names) - case_name_set)
    if unexpected_rows:
        issues.append(f"result rows without CASES entries: {unexpected_rows}")

    return issues


def _registered_route_issues() -> list[str]:
    """A new POST drawing route must not escape the gate by omitting its Case."""
    from scripts.skia_service_no_pillow import route_for_case
    from src.core.main import app

    schema = app.openapi()
    registered = {
        path for path, methods in schema["paths"].items() if path.startswith("/api/pjsk") and "post" in methods
    }
    covered = set()
    issues = []
    for case in CASES:
        try:
            covered.add(route_for_case(case, schema))
        except ValueError as exc:
            if case.release_required:
                issues.append(str(exc))
    issues.extend(f"drawing route without a registered Case: {path}" for path in sorted(registered - covered))
    return issues


def _legacy_layout_issues() -> list[str]:
    """Do not let two backends sharing BASIC metrics hide drift from an RAQM baseline."""
    from PIL import ImageFont

    if ImageFont.core.HAVE_RAQM:
        return [
            "TMP fallback metrics require the verified BASIC baseline; this Pillow build defaults to RAQM. "
            "Native RAQM parity must be established before retiring Pillow in this environment."
        ]
    return []


def _fmt(value, spec: str = "") -> str:
    if value is None:
        return "-"
    return format(value, spec) if spec else str(value)


def _summary_group_key(row: dict) -> str:
    status = row.get("status", "?")
    if status == "skia-none" and str(row.get("note", "")).startswith(_KNOWN_BLOCKED_PREFIX):
        return "skia-none (known-blocked)"
    return status


_STATUS_ORDER = (
    "ok",
    "over-budget",
    "size-mismatch",
    "skia-none",
    "skia-none (known-blocked)",
    "pillow-only",
    "pillow-none",
    "skia-error",
    "pillow-error",
    "build-error",
    "harness-error",
    "skipped",
    "no-payload",
)


def write_summary_md(
    rows: list[dict],
    out_dir: Path,
    *,
    strict: bool = False,
    strict_issues: list[str] | None = None,
) -> Path:
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(_summary_group_key(row), []).append(row)

    failures = [r for r in rows if _is_failure(r, strict=strict)]
    lines = [
        "# Skia parity sweep (real payloads)",
        "",
        (
            f"Payload dir: `{PAYLOAD_DIR.relative_to(REPO_ROOT)}` | mode: "
            f"{'strict' if strict else 'development'} | cases: {len(rows)} | failures: {len(failures)}"
        ),
        "",
        (
            "Strict mode requires pixel parity, pure native drawers AND pure native service requests for public cases. "
            "Proprietary MySekai and symbol/stamps rows are diagnostic and do not determine release acceptance."
            if strict
            else "known-blocked / pillow-only / skipped / no-payload rows are expected deviations, not failures."
        ),
        "",
    ]
    if strict_issues:
        lines.extend(["## Strict coverage issues", "", *[f"- {issue}" for issue in strict_issues], ""])
    order = [s for s in _STATUS_ORDER if s in grouped] + [s for s in grouped if s not in _STATUS_ORDER]
    for status in order:
        group = grouped[status]
        lines.append(f"## {status} ({len(group)})")
        lines.append("")
        lines.append("| endpoint | size | mean | p99 | note |")
        lines.append("|---|---|---|---|---|")
        for row in sorted(group, key=lambda r: r["endpoint"]):
            size = "x".join(str(v) for v in row["size_pil"]) if row.get("size_pil") else "-"
            if row.get("size_skia") and row.get("size_pil") != row.get("size_skia"):
                size += " / " + "x".join(str(v) for v in row["size_skia"])
            note = row.get("note") or row.get("error") or ""
            if strict:
                check = row.get("no_pillow", {})
                note += f"; no-Pillow: {check.get('status', 'not-run')} {check.get('error', '')}"
                service = row.get("service_no_pillow", {})
                note += f"; service: {service.get('status', 'not-run')} {service.get('error', '')}"
            lines.append(f"| {row['endpoint']} | {size} | {_fmt(row.get('mean'))} | {_fmt(row.get('p99'))} | {note} |")
        lines.append("")
    path = out_dir / "SUMMARY.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


async def sweep(only: set[str] | None, out_dir: Path, mysekai_real) -> list[dict]:
    """Run serially to keep correctness output deterministic and resource use bounded."""
    rows: list[dict] = []
    for case in CASES:
        if only is not None and case.name not in only:
            continue
        row = await _run_one(case, mysekai_real, out_dir)
        rows.append(row)
        print(  # noqa: T201
            f"{row.get('status', '?'):<12} {case.name:<38} mean={_fmt(row.get('mean')):<8} {row.get('error', '')}"
        )
    return rows


def main() -> int:
    global SAVE_IMAGES

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", help="development-only comma-separated payload names to run (default: all)")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="output directory for results/SBS images")
    parser.add_argument(
        "--save-images",
        action="store_true",
        help="also save independent RGBA Pillow/native PNGs for release comparisons",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Pillow-removal gate: require all cases, budgets, fixtures and result rows; accept only status=ok",
    )
    args = parser.parse_args()
    SAVE_IMAGES = args.save_images

    only: set[str] | None = None
    if args.only:
        only = {name.strip() for name in args.only.split(",") if name.strip()}
        unknown = only - {c.name for c in CASES}
        if unknown:
            parser.error(f"unknown case name(s): {', '.join(sorted(unknown))}")

    setup()
    out_dir = resolve_cli_path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    on_disk = {p.stem for p in PAYLOAD_DIR.glob("*.json")}
    unmapped_fixtures = sorted(on_disk - {c.name for c in CASES})
    for unmapped in unmapped_fixtures:
        print(f"[warn] payload without a case mapping: {unmapped}")  # noqa: T201

    try:
        mysekai_real = _load_mysekai_real()
    except Exception as exc:
        print(f"[warn] mysekai drawer.real.py failed to load: {type(exc).__name__}: {exc}")  # noqa: T201
        mysekai_real = None
    if mysekai_real is not None:
        bypass_caches(mysekai_real)

    rows = asyncio.run(sweep(only, out_dir, mysekai_real))
    cases_by_name = {case.name: case for case in CASES}
    for row in rows:
        case = cases_by_name.get(row["endpoint"])
        row["release_required"] = case.release_required if case is not None else True
    if args.strict:
        for row in rows:
            case = cases_by_name.get(row["endpoint"])
            if row.get("status") == "ok" and case is not None:
                row["no_pillow"] = run_clean_case(case, PAYLOAD_DIR / f"{case.name}.json")
                if row["no_pillow"].get("status") == "ok":
                    row["service_no_pillow"] = run_service_case(case, PAYLOAD_DIR / f"{case.name}.json")
    strict_issues = (
        _strict_gate_issues(rows, on_disk, only) + _legacy_layout_issues() + _registered_route_issues()
        if args.strict
        else []
    )

    results_path = out_dir / "results.json"
    with open(results_path, "w", encoding="utf-8") as fh:
        json.dump(
            {"payload_dir": str(PAYLOAD_DIR), "cases": rows, "strict_issues": strict_issues},
            fh,
            ensure_ascii=False,
            indent=2,
        )
    summary_path = write_summary_md(rows, out_dir, strict=args.strict, strict_issues=strict_issues)

    counts = Counter(_summary_group_key(r) for r in rows)
    failures = sum(1 for r in rows if _is_failure(r, strict=args.strict))
    print(f"\n=== status counts === {dict(counts)}")  # noqa: T201
    print(f"failures ({'strict' if args.strict else 'development'} mode): {failures}")  # noqa: T201
    if strict_issues:
        print("strict coverage issues:")  # noqa: T201
        for issue in strict_issues:
            print(f"  - {issue}")  # noqa: T201
    print(f"results: {results_path}\nsummary: {summary_path}")  # noqa: T201
    return 1 if failures or strict_issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
