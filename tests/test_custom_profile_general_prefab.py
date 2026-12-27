from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import pytest

from src.sekai.profile.custom_profile.general_prefab import (
    CHARA_LIST,
    GENERAL_FONT_EB,
    GeneralAssetImageOp,
    GeneralFontRef,
    GeneralPrefabDisplayList,
    GeneralPrefabPalette,
    GeneralRoundedRectOp,
    GeneralSpriteChoiceOp,
    GeneralSpriteOp,
    GeneralTextOp,
    GeneralViewportOp,
    PillowGeneralPrefabAdapter,
    _tmp_autosize,
    _tmp_wrap_glyphs,
    _TMPGlyph,
    _wrap_text,
    _wrap_tokens,
    build_general_prefab_display_list,
)
from src.sekai.profile.custom_profile.renderer import GENERAL_LABELS, GENERAL_NATIVE_SIZES, GENERAL_PREFAB_PALETTE

FIXTURE_NAME = "<#DAC>星<#B68>雲<#9CF>夏<#FCA>希"
FIXTURE_COMMENT = "<#DAC>瑞希/<#849>ニーゴ/<#8D4>モモジャン"
PALETTE = GeneralPrefabPalette(
    input_tint=(0.921569, 0.921569, 0.94902, 0.8),
    dark_tint=(0.266667, 0.266667, 0.4, 1.0),
    total_line_tint=(0.654902, 0.654902, 0.737255, 1.0),
    text=(58, 65, 82, 255),
    label_text=(72, 84, 104, 255),
)
PROFILE_CONTEXT = {
    "user": {"name": FIXTURE_NAME},
    "userProfile": {"word": FIXTURE_COMMENT},
    "totalPower": {"totalPower": 400477},
}
LABELS = {"comment_title": "个性签名", "total_power": "综合力"}
STATS_LABELS = {
    **LABELS,
    "multi_live_title": "多人演出",
    "multi_live_count_suffix": "次",
    "challenge_live_title": "挑战演出",
    "challenge_live_solo": "单人",
    "character_rank_tab": "角色收藏等级",
    "challenge_stage_tab": "挑战舞台",
    "music_clear": "完成",
    "music_full_combo": "FULL COMBO",
    "music_all_perfect": "ALL PERFECT",
}
MUSIC_DIFFICULTIES = (
    ("easy", "EASY", (73, 211, 111, 255)),
    ("normal", "NORMAL", (65, 198, 222, 255)),
    ("hard", "HARD", (241, 201, 65, 255)),
    ("expert", "EXPERT", (236, 74, 115, 255)),
    ("master", "MASTER", (166, 89, 214, 255)),
    ("append", "APPEND", (218, 116, 221, 255)),
)


class FixtureMetrics:
    """Deterministic widths matching the important decisions in the captured fixture."""

    def text_bbox(
        self,
        text: str,
        font: GeneralFontRef,
        size: int,
    ) -> tuple[float, float, float, float]:
        del font
        if text == FIXTURE_NAME:
            width = 520 if size > 24 else 507
        elif text == "综合力":
            width = 90
        else:
            width = len(text) * 22
        return (0, 0, width, min(size, 30))


class MonospaceMetrics:
    def text_bbox(
        self,
        text: str,
        font: GeneralFontRef,
        size: int,
    ) -> tuple[float, float, float, float]:
        del font, size
        return (0, 0, len(text), 1)


def test_wrap_tokens_keeps_ascii_words_and_splits_cjk_and_punctuation() -> None:
    assert _wrap_tokens("abc.def/ghi 中文!") == ["abc.def/ghi", " ", "中", "文", "!"]
    assert _wrap_tokens("") == []


def test_wrap_text_preserves_greedy_word_and_character_fallbacks() -> None:
    metrics = MonospaceMetrics()
    font = GeneralFontRef()

    assert _wrap_text(metrics, "ab cd中文", font, 12, 4) == ["ab ", "cd中文"]
    assert _wrap_text(metrics, "abcdef中", font, 12, 3) == ["abc", "def", "中"]
    assert _wrap_text(metrics, "first\nsecond", font, 12, 20) == ["first", "second"]
    assert _wrap_text(metrics, "", font, 12, 20) == [""]


def _build(file_name: str, size: tuple[int, int]) -> GeneralPrefabDisplayList:
    display_list = build_general_prefab_display_list(
        file_name,
        size=size,
        profile_context=PROFILE_CONTEXT,
        labels=LABELS,
        metrics=FixtureMetrics(),
        palette=PALETTE,
    )
    assert display_list is not None
    return display_list


def test_pillow_adapter_replays_ops_in_order_and_reuses_measured_font() -> None:
    calls: list[tuple[str, tuple[float, float, float, float], Image.Resampling]] = []
    font_calls: list[tuple[int, bool]] = []

    def font_factory(size: int, bold: bool) -> ImageFont.ImageFont:
        font_calls.append((size, bold))
        return ImageFont.load_default()

    def paste_sprite(
        image: Image.Image,
        name: str,
        rect: tuple[float, float, float, float],
        *,
        tint=None,
        sliced_border=None,
        resample=Image.Resampling.LANCZOS,
    ) -> bool:
        del tint, sliced_border
        calls.append((name, rect, resample))
        ImageDraw.Draw(image).rectangle(tuple(round(value) for value in rect), fill=(255, 0, 0, 255))
        return True

    adapter = PillowGeneralPrefabAdapter(font_factory, paste_sprite)
    display_list = GeneralPrefabDisplayList(
        "test",
        (32, 20),
        (
            GeneralSpriteOp("sprite", (0, 0, 4, 4), sampling="bicubic"),
            GeneralTextOp("A", (8, 2), 12, (255, 255, 255, 255)),
            GeneralTextOp("B", (16, 2), 12, (255, 255, 255, 255)),
        ),
    )

    adapter.text_bbox("measure", GeneralFontRef(), 12)
    image = adapter.render(display_list)

    assert calls == [("sprite", (0, 0, 4, 4), Image.Resampling.BICUBIC)]
    assert font_calls == [(12, True)]
    assert image.getbbox() is not None


def test_pillow_adapter_sprite_choice_uses_first_available_then_text_fallback() -> None:
    attempts: list[str] = []

    def paste_sprite(image, name, rect, **kwargs):
        del rect, kwargs
        attempts.append(name)
        if name != "second":
            return False
        ImageDraw.Draw(image).rectangle((0, 0, 3, 3), fill=(255, 0, 0, 255))
        return True

    adapter = PillowGeneralPrefabAdapter(lambda *_args: ImageFont.load_default(), paste_sprite)
    choice = GeneralSpriteChoiceOp(
        ("first", "second", "third"),
        (0, 0, 4, 4),
        fallback_text=GeneralTextOp("X", (2, 2), 12, (255, 255, 255, 255), "mm"),
    )
    image = adapter.render(GeneralPrefabDisplayList("choice", (8, 8), (choice,)))

    assert attempts == ["first", "second"]
    assert image.getbbox() is not None

    attempts.clear()
    fallback = PillowGeneralPrefabAdapter(
        lambda *_args: ImageFont.load_default(),
        lambda _image, name, _rect, **_kwargs: attempts.append(name) or False,
    ).render(GeneralPrefabDisplayList("fallback", (16, 16), (choice,)))
    assert attempts == ["first", "second", "third"]
    assert fallback.getbbox() is not None


def test_shared_general_prefab_rejects_an_unmigrated_name() -> None:
    with pytest.raises(ValueError, match="unsupported shared"):
        _build("Deck", (783, 242))


def _build_stats(
    file_name: str,
    size: tuple[int, int],
    profile_context: dict,
    *,
    asset_paths: dict[str, Path | None] | None = None,
) -> GeneralPrefabDisplayList | None:
    return build_general_prefab_display_list(
        file_name,
        size=size,
        profile_context=profile_context,
        labels=STATS_LABELS,
        metrics=FixtureMetrics(),
        palette=PALETTE,
        asset_paths=asset_paths,
        music_difficulties=MUSIC_DIFFICULTIES,
    )


def test_pillow_adapter_replays_fallback_and_optional_asset_policy(tmp_path: Path) -> None:
    loaded_path = tmp_path / "loaded.png"

    def paste_missing(*args, **kwargs) -> bool:
        del args, kwargs
        return False

    def load_asset(path: Path | None) -> Image.Image | None:
        if path == loaded_path:
            return Image.new("RGBA", (2, 2), (0, 255, 0, 255))
        return None

    adapter = PillowGeneralPrefabAdapter(
        lambda size, bold: ImageFont.load_default(),
        paste_missing,
        load_asset,
    )
    display_list = GeneralPrefabDisplayList(
        "resource-policy",
        (16, 8),
        (
            GeneralSpriteOp(
                "missing",
                (0, 0, 4, 4),
                resource_policy="fallback",
                fallback=GeneralRoundedRectOp((0, 0, 4, 4), 0, (255, 0, 0, 255)),
            ),
            GeneralAssetImageOp("optional_missing", None, (4, 0, 8, 4), resource_policy="optional"),
            GeneralAssetImageOp("loaded", loaded_path, (8, 0, 12, 4), resource_policy="required"),
        ),
    )

    image = adapter.render(display_list)

    assert image.getpixel((1, 1)) == (255, 0, 0, 255)
    assert image.getpixel((5, 1)) == (0, 0, 0, 0)
    assert image.getpixel((9, 1)) == (0, 255, 0, 255)

    required_missing = GeneralPrefabDisplayList(
        "required",
        (4, 4),
        (GeneralAssetImageOp("required_missing", None, (0, 0, 4, 4), resource_policy="required"),),
    )
    with pytest.raises(FileNotFoundError, match="required_missing"):
        adapter.render(required_missing)


def test_character_rank_builder_does_not_draw_challenge_stage_values() -> None:
    base_context = {"userCharacters": [{"characterId": 21, "characterRank": 28}]}
    first = _build_stats(
        "CharacterRankAndChallengeStage",
        (908, 813),
        {
            **base_context,
            "userChallengeLiveSoloStages": [{"characterId": 21, "rank": 1}],
        },
    )
    second = _build_stats(
        "CharacterRankAndChallengeStage",
        (908, 813),
        {
            **base_context,
            "userChallengeLiveSoloStages": [{"characterId": 21, "rank": 150}],
        },
    )

    assert first == second


def test_pillow_adapter_replays_all_viewport_children_before_hard_crop() -> None:
    replayed: list[str] = []

    def paste_sprite(
        image: Image.Image,
        name: str,
        rect: tuple[float, float, float, float],
        **kwargs,
    ) -> bool:
        del kwargs
        replayed.append(name)
        ImageDraw.Draw(image).rectangle(rect, fill=(255, 0, 0, 255))
        return True

    adapter = PillowGeneralPrefabAdapter(
        lambda size, bold: ImageFont.load_default(),
        paste_sprite,
    )
    display_list = GeneralPrefabDisplayList(
        "viewport",
        (8, 4),
        (
            GeneralViewportOp(
                offset=(2, 1),
                viewport_size=(4, 2),
                content_size=(4, 6),
                children=(
                    GeneralSpriteOp("visible", (0, 0, 4, 2)),
                    GeneralSpriteOp("fully-clipped", (0, 4, 4, 6)),
                ),
            ),
        ),
    )

    image = adapter.render(display_list)

    assert replayed == ["visible", "fully-clipped"]
    assert image.getpixel((3, 1)) == (255, 0, 0, 255)
    assert image.getpixel((3, 3)) == (0, 0, 0, 0)


class AdvanceMetrics:
    """Half-em Latin / full-em CJK pen advances, so layouts are exact to compute by hand."""

    @staticmethod
    def _advance(text: str, size: float) -> float:
        return sum(size * (0.5 if char.isascii() else 1.0) for char in text)

    def text_bbox(self, text: str, font: GeneralFontRef, size: float) -> tuple[float, float, float, float]:
        del font
        return (0.0, -0.88 * size, self._advance(text, size), 0.12 * size)

    def text_advance(self, text: str, font: GeneralFontRef, size: float) -> float:
        del font
        return self._advance(text, size)


def _game(file_name: str, profile_context: dict, **kwargs) -> GeneralPrefabDisplayList:
    display_list = build_general_prefab_display_list(
        file_name,
        size=GENERAL_NATIVE_SIZES[file_name],
        profile_context=profile_context,
        labels=GENERAL_LABELS["jp"],
        metrics=AdvanceMetrics(),
        palette=GENERAL_PREFAB_PALETTE,
        **kwargs,
    )
    assert display_list is not None
    return display_list


def _texts(display_list: GeneralPrefabDisplayList) -> list[GeneralTextOp]:
    return [op for op in display_list.ops if isinstance(op, GeneralTextOp)]


def _sprites(display_list: GeneralPrefabDisplayList) -> list[GeneralSpriteOp]:
    return [op for op in display_list.ops if isinstance(op, GeneralSpriteOp)]


def test_tmp_autosize_follows_the_textmeshpro_search() -> None:
    # Fits at the base size: grows by halving towards the upper bound until the bounds meet.
    assert _tmp_autosize(lambda size: size <= 40.0, 32.0, 18.0, 72.0) == pytest.approx(40.0, abs=0.06)
    # Overflows at the base size: shrinks towards the lower bound in 1/20 steps.
    assert _tmp_autosize(lambda size: size <= 24.3, 32.0, 18.0, 32.0) == pytest.approx(24.3, abs=0.06)
    # Never below the minimum, even when nothing fits.
    assert _tmp_autosize(lambda size: False, 32.0, 18.0, 32.0) == 18.0


def test_tmp_wrap_uses_the_game_line_breaking_rules() -> None:
    def wrap(text: str, width: float) -> list[str]:
        glyphs = [_TMPGlyph(char, 10.0, (0, 0, 0, 255)) for char in text]
        lines = _tmp_wrap_glyphs(glyphs, lambda line: sum(10.0 for _ in line), width)
        return ["".join(glyph.char for glyph in line) for line in lines]

    # Break after a space; the breaking space takes no room at the line end.
    assert wrap("ab cd", 30.0) == ["ab", "cd"]
    # CJK characters break anywhere...
    assert wrap("一二三四", 20.0) == ["一二", "三四"]
    # ...but a following character ("。") never starts a line, so the break moves back.
    assert wrap("一二。四", 20.0) == ["一", "二。", "四"]
    # A leading character ("「") never ends a line.
    assert wrap("一「二三", 20.0) == ["一", "「二", "三"]
    # The first word of a line splits by character when it cannot fit.
    assert wrap("abcdef", 30.0) == ["abc", "def"]


def test_edit_user_name_renders_tmp_rich_text_colours() -> None:
    display_list = _game("EditUserName", {"user": {"name": FIXTURE_NAME}})

    assert _sprites(display_list) == [
        GeneralSpriteOp(
            "bg_base_r16_wh",
            (0.0, 0.0, 548.0, 64.0),
            tint=GENERAL_PREFAB_PALETTE.input_tint,
            sliced_border=(21, 21, 21, 21),
        )
    ]
    texts = _texts(display_list)
    # <#DAC> etc. are TMP colour tags (the name TextBox has rich text on), never drawn as text.
    assert [(op.text, op.fill) for op in texts] == [
        ("星", (221, 170, 204, 255)),
        ("雲", (187, 102, 136, 255)),
        ("夏", (153, 204, 255, 255)),
        ("希", (255, 204, 170, 255)),
    ]
    assert [op.pos[0] for op in texts] == [38.0, 70.0, 102.0, 134.0]
    assert [op.pos[1] for op in texts] == pytest.approx([32.0 + 0.38 * 32] * 4)
    assert {op.anchor for op in texts} == {"ls"}


def test_x_always_draws_logo_id_and_button() -> None:
    display_list = _game("X", {"userProfile": {"twitterId": "sekai_test"}})

    assert [op.name for op in _sprites(display_list)] == ["bg_base_r16_wh", "icon_X", "btn_round_h56_wh"]
    texts = _texts(display_list)
    assert [op.text for op in texts] == ["@", "sekai_test", "Xへ"]
    assert texts[0].anchor == "ms"
    assert texts[0].pos[0] == pytest.approx(109.0)
    assert texts[1].anchor == "ls"
    assert texts[1].pos[0] == pytest.approx(127.25)
    assert texts[1].size == 32.0
    assert texts[2].font == GENERAL_FONT_EB
    assert texts[2].pos[0] == pytest.approx(692.5)

    long_id = _game("X", {"userProfile": {"twitterId": "x" * 40}})
    # Auto-size 18..32: 40 half-em glyphs need 17.8 px to fit 356.5 px, so the minimum wins.
    assert _texts(long_id)[1].size == 18.0


def test_comment_wraps_with_tmp_spacing_and_keeps_rich_text() -> None:
    display_list = _game("Comment", {"userProfile": {"word": "<#f00>赤</color>" + "あ" * 20}})

    title = _texts(display_list)[0]
    assert (title.text, title.font, title.letter_spacing) == ("ひと言", GENERAL_FONT_EB, pytest.approx(-1.6))
    assert _sprites(display_list)[0].rect == (0.0, 50.0, 638.0, 190.5)
    body = _texts(display_list)[1:]
    assert (body[0].text, body[0].fill) == ("赤", (255, 0, 0, 255))
    # Top-left text: first baseline = top + 0.88 em; line advance = (2.0 - 0.80) em.
    assert body[0].pos == (16.0, pytest.approx(79.0 + 0.88 * 32))
    spacing = 15.25 * 0.32
    per_line = int((562.0 + spacing) // (32.0 + spacing))
    assert body[1].text == "あ" * (per_line - 1)
    assert body[2].pos[1] == pytest.approx(body[1].pos[1] + 1.2 * 32)
    assert [op.letter_spacing for op in body] == pytest.approx([spacing] * len(body))


def test_total_power_shows_the_current_event_limit() -> None:
    plain = _game("TotalPower", {"totalPower": {"totalPower": 400477}})
    assert [op.name for op in _sprites(plain)] == [
        "bg_base_wh",
        "icon_deckPower_wh",
        "btn_circle_h56_wh",
        "icon_infomation_wh",
    ]
    assert [(op.text, op.anchor, op.pos[0]) for op in _texts(plain)] == [
        ("総合力", "ms", 47.0),
        ("400477", "rs", 312.5),
    ]

    limited = _game("TotalPower", {"totalPower": {"totalPower": 400477}}, total_power_limit=336000)
    texts = _texts(limited)
    assert [op.text for op in texts] == ["総合力", "イベント制限", "336000"]
    assert texts[2].fill == (255, 51, 102, 255)
    assert any(op.name == "bg_base_r8_wh" and op.tint == (255, 51, 102, 255) for op in _sprites(limited))

    not_limited = _game("TotalPower", {"totalPower": {"totalPower": 300000}}, total_power_limit=336000)
    assert [op.text for op in _texts(not_limited)] == ["総合力", "300000"]


def test_multi_and_challenge_live_follow_their_views(tmp_path: Path) -> None:
    multi = _game("MultiLive", {"userMultiLiveTopScoreCount": {"mvp": 12, "superStar": 3}})
    assert [op.text for op in _texts(multi)] == ["みんなでライブ", "MVP", "12回", "SUPER", "STAR", "3回"]
    empty = _game("MultiLive", {"userMultiLiveTopScoreCount": "bad"})
    assert [op.text for op in _texts(empty)][-1] == "回"

    icon = tmp_path / "chara.png"
    challenge = _game(
        "ChallengeLive",
        {"userChallengeLiveSoloResult": {"characterId": 21, "highScore": 123456}},
        asset_paths={"challenge_character_icon": icon},
    )
    assert [op for op in challenge.ops if isinstance(op, GeneralAssetImageOp)] == [
        GeneralAssetImageOp("challenge_character_icon", icon, (164.0, 79.5, 250.0, 165.5), resource_policy="optional")
    ]
    assert _texts(challenge)[-1].text == "123456"
    none = _game("ChallengeLive", {"userChallengeLiveSoloResult": {"characterId": 0, "highScore": 0}})
    assert not [op for op in none.ops if isinstance(op, GeneralAssetImageOp)]
    assert _texts(none)[-1].text == "0"


def test_music_clear_info_draws_every_difficulty_and_the_append_column() -> None:
    context = {
        "userMusicDifficultyClearCount": [
            {"musicDifficultyType": "easy", "liveClear": 11, "fullCombo": 7, "allPerfect": 3},
            {"musicDifficultyType": "append", "liveClear": 5, "fullCombo": 2, "allPerfect": 1},
        ]
    }
    info = _game("MusicClearInfo", context)
    texts = [op.text for op in _texts(info)]
    assert texts[0] == "クリア"
    assert texts.count("APPEND") == 2
    assert sum(text in {"EASY", "NORMAL", "HARD", "EXPERT", "MASTER"} for text in texts) == 10
    assert texts.count("11") == texts.count("7") == texts.count("5") == texts.count("2") == 1
    assert next(op for op in _sprites(info) if op.name == "music_difficulty_append_tag").rect == (
        726.0,
        80.5,
        854.0,
        120.5,
    )
    dots = [op for op in _sprites(info) if op.name == "line_dot_h4_wh_v"]
    assert len(dots) == 20
    assert dots[0].rect == (710.0, 155.5, 714.0, 163.5)

    tabs = _game("MusicClearSelectTabInfo", context)
    tab_texts = _texts(tabs)
    assert [(op.text, op.fill) for op in tab_texts[:3]] == [
        ("クリア", (68, 68, 102, 255)),
        ("フルコンボ", (255, 255, 255, 255)),
        ("AP", (255, 255, 255, 255)),
    ]
    # Only the middle cell keeps its divider line (cell 0 is selected).
    lines = [op for op in _sprites(tabs) if op.name == "bg_base_wh"]
    assert [op.rect for op in lines] == [(576.0, pytest.approx(52.625), 580.0, pytest.approx(84.625))]


def test_character_rank_tabs_cells_and_scrollbar(tmp_path: Path) -> None:
    context = {"userCharacters": [{"characterId": 21, "characterRank": 86}]}
    icons = {
        f"character_rank_icon:{character_id}": tmp_path / f"{character_id}.png"
        for _nickname, character_id in CHARA_LIST
        if character_id is not None
    }
    full = _game("CharacterRankAndChallengeStage", context, asset_paths=icons)
    head = full.ops[:2]
    assert [op.rect for op in head] == [(74.0, 24.0, 834.0, 81.0), (74.0, 24.0, 454.0, 81.0)]
    # Two cells with the first selected: no divider line at all.
    assert not [op for op in _sprites(full) if op.name == "bg_base_wh"]
    rank = next(op for op in _texts(full) if op.text == "86")
    assert rank.pos[0] == pytest.approx(164.5)

    scroll = _game("CharacterRankAndChallengeStageScroll", context, asset_paths=icons)
    viewport = next(op for op in scroll.ops if isinstance(op, GeneralViewportOp))
    assert viewport.offset == (24.0, 104.0)
    handle = scroll.ops[-1]
    assert isinstance(handle, GeneralSpriteOp)
    assert handle.rect == pytest.approx((884.0, 104.0, 892.0, 104.0 + 0.61314 * 400.0 + 20.0))
