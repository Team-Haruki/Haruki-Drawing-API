from __future__ import annotations

from pathlib import Path

import pytest

from scripts.parity_payloads import gen_card, gen_custom_profile, gen_deck_event, gen_music_score, gen_profile
from scripts.parity_payloads.common import normalize_extended_json
from scripts.parity_payloads.gen_sk_misc_stamp import count_csb_stop_texts


def test_normalize_extended_json_converts_nested_mongo_wrappers():
    value = {
        "integer": {"$numberLong": "42"},
        "small_integer": {"$numberInt": "7"},
        "decimal": {"$numberDouble": "1.25"},
        "identifier": {"$oid": 123},
        "timestamp": {"$date": {"$numberLong": "1600000000000"}},
        "items": [{"$numberInt": "9"}, {"nested": {"$oid": "abc"}}],
    }

    assert normalize_extended_json(value) == {
        "integer": 42,
        "small_integer": 7,
        "decimal": 1.25,
        "identifier": "123",
        "timestamp": 1_600_000_000_000,
        "items": [9, {"nested": "abc"}],
    }


def test_normalize_extended_json_preserves_unknown_wrapper_and_scalar():
    assert normalize_extended_json({"$unknown": {"$numberInt": "3"}}) == {"$unknown": 3}
    assert normalize_extended_json("plain") == "plain"


@pytest.mark.parametrize(
    ("points", "expected"),
    [
        ([], 1),
        ([{"rank": 10, "time": 0, "score": 100}], 1),
        (
            [
                {"rank": 10, "time": 300_000, "score": 100},
                {"rank": 10, "time": 0, "score": 100},
                {"rank": 10, "time": 60_000, "score": 100},
                {"rank": 10, "time": 120_000, "score": 100},
                {"rank": 10, "time": 180_000, "score": 100},
                {"rank": 10, "time": 240_000, "score": 100},
            ],
            2,
        ),
        (
            [
                {"rank": 10, "time": 0, "score": 100},
                {"rank": 10, "time": 60_000, "score": 100},
                {"rank": 10, "time": 120_000, "score": 200},
                {"rank": 101, "time": 180_000, "score": 200},
                {"rank": 10, "time": 300_001, "score": 200},
            ],
            1,
        ),
    ],
)
def test_count_csb_stop_texts_matches_segment_rules(points, expected):
    assert count_csb_stop_texts(points) == expected


def _omakase_meta(difficulty: str, value: float) -> dict:
    return {
        "difficulty": difficulty,
        "music_time": value,
        "event_rate": value,
        "base_score": value,
        "base_score_auto": value,
        "fever_score": value,
        "fever_end_time": value,
        "tap_count": value,
        "skill_score_solo": [value] * 6,
        "skill_score_auto": [value] * 6,
        "skill_score_multi": [value] * 6,
    }


def test_inject_omakase_averages_supported_difficulties_in_place() -> None:
    metas = [
        _omakase_meta("master", 1.0),
        _omakase_meta("expert", 2.0),
        _omakase_meta("hard", 4.0),
        _omakase_meta("easy", 100.0),
    ]

    result = gen_music_score._inject_omakase(metas)

    assert result is metas
    generated = result[-3:]
    assert [item["difficulty"] for item in generated] == ["master", "expert", "hard"]
    assert all(item["music_id"] == 10000 for item in generated)
    assert all(item["music_time"] == pytest.approx(7 / 3) for item in generated)
    assert all(item["event_rate"] == 2.0 for item in generated)
    assert all(item["tap_count"] == 2.0 for item in generated)
    assert all(item["skill_score_solo"] == pytest.approx([7 / 3] * 6) for item in generated)


def test_inject_omakase_preserves_existing_or_empty_input() -> None:
    existing = [{"music_id": 10000, "difficulty": "master"}]
    unsupported = [_omakase_meta("easy", 1.0)]

    assert gen_music_score._inject_omakase(existing) is existing
    assert gen_music_score._inject_omakase(unsupported) == unsupported


def test_suite_music_results_merges_flat_and_nested_results(monkeypatch: pytest.MonkeyPatch) -> None:
    suite = {
        "userMusicResults": [
            {"musicId": 1, "musicDifficultyType": "master", "fullComboFlg": True},
            {"musicId": 2, "musicDifficulty": "expert", "playResult": "not_clear"},
        ],
        "userMusics": [
            {
                "musicId": 1,
                "userMusicDifficultyStatuses": [
                    {
                        "musicDifficulty": "master",
                        "userMusicResults": [
                            {"fullPerfectFlg": True},
                            {"musicId": 3, "musicDifficultyType": "hard", "playResult": "clear"},
                        ],
                    }
                ],
            }
        ],
    }
    monkeypatch.setattr(gen_music_score.common, "load_suite", lambda: suite)
    gen_music_score._suite_music_results.cache_clear()

    assert gen_music_score._suite_music_results() == {
        "master": {1: "ap"},
        "expert": {2: "not_clear"},
        "hard": {3: "clear"},
    }

    gen_music_score._suite_music_results.cache_clear()


@pytest.mark.parametrize(
    ("strategy", "expected"),
    [
        ("max", [3.0, 2.0, 1.0]),
        ("min", [1.0, 2.0, 3.0]),
        ("avg", [2.0, 2.0, 2.0]),
        ("unchanged", [3.0, 1.0, 2.0]),
    ],
)
def test_ordered_board_skills_applies_strategy_without_mutating_input(strategy: str, expected: list[float]) -> None:
    skills = [3.0, 1.0, 2.0]

    assert gen_music_score._ordered_board_skills(skills, strategy) == expected
    assert skills == [3.0, 1.0, 2.0]


def test_build_board_row_populates_each_live_type(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gen_music_score, "_play_level", lambda _music_id, _difficulty: (30, True))
    monkeypatch.setattr(gen_music_score, "_display_title", lambda _music: "Display title")
    monkeypatch.setattr(gen_music_score, "_jacket_path", lambda _name: "cover.png")
    skills = [1.0] * 5
    meta = {
        "difficulty": "master",
        "event_rate": 120,
        "music_time": 100.0,
        "tap_count": 200,
        "base_score": 100.0,
        "base_score_auto": 80.0,
        "fever_score": 20.0,
        "skill_score_solo": [1.0] * 5,
        "skill_score_auto": [1.0] * 5,
        "skill_score_multi": [1.0] * 5,
    }

    row = gen_music_score._build_board_row(1, {"assetbundleName": "jacket"}, meta, skills, skills, 300_000, 400.0, 28.0)

    assert row is not None
    assert row["level"] == 30
    assert row["is_plus"] is True
    assert row["music_title"] == "Display title"
    assert row["music_cover_path"] == "cover.png"
    assert row["tps"] == 2.0
    assert {"solo_score", "auto_score", "multi_score"} <= row.keys()
    monkeypatch.setattr(gen_music_score, "_play_level", lambda _music_id, _difficulty: (0, False))
    assert (
        gen_music_score._build_board_row(1, {"assetbundleName": "jacket"}, meta, skills, skills, 300_000, 400.0, 28.0)
        is None
    )


def test_find_valid_score_ranges_returns_exact_boundaries_and_honors_limit() -> None:
    rows = gen_music_score._find_valid_score_ranges(target=1000, basic_point=100, max_event_bonus=3, limit=2)

    assert rows == [
        {"event_bonus": 0, "boost": 1, "score_min": 2_000_000, "score_max": 2_019_999},
        {"event_bonus": 0, "boost": 2, "score_min": 0, "score_max": 19_999},
    ]
    for row in rows:
        assert gen_music_score._calc_control_points(row["score_min"], row["event_bonus"], 100, row["boost"]) == 1000
        assert gen_music_score._calc_control_points(row["score_max"], row["event_bonus"], 100, row["boost"]) == 1000


def test_score_range_for_bonus_rejects_unreachable_target() -> None:
    assert gen_music_score._score_range_for_bonus(target=1001, basic_point=100, event_bonus=0, boost=2) is None


@pytest.mark.parametrize(
    ("requested", "expected_level"),
    [
        (3, 3),
        (4, 3),
        (0, 1),
    ],
)
def test_resolve_level_visual_selects_expected_usable_level(requested: int, expected_level: int) -> None:
    levels = [
        {"level": 0},
        {"level": 1, "assetbundleName": "first"},
        {"level": 3, "honorRarity": "high"},
        {"level": 5, "assetbundleName": "last"},
    ]

    assert gen_profile._resolve_level_visual(levels, requested)["level"] == expected_level


def test_resolve_level_visual_returns_none_without_usable_levels() -> None:
    assert gen_profile._resolve_level_visual([{"level": 1}], 1) is None


class _FakeProfileAssets:
    @staticmethod
    def region_asset(*paths: str) -> str:
        return f"region/{paths[0]}"

    @staticmethod
    def static(path: str) -> str:
        return f"static/{path}"


def test_build_normal_honor_composes_event_assets(monkeypatch: pytest.MonkeyPatch) -> None:
    info = {
        "groupId": 10,
        "assetbundleName": "event_rank",
        "honorRarity": "high",
        "levels": [],
    }
    group = {"honorType": "event", "backgroundAssetbundleName": "event_bg", "frameName": "event_frame"}
    monkeypatch.setattr(gen_profile, "_honor_by_id", lambda: {1: info})
    monkeypatch.setattr(gen_profile, "_honor_group", lambda _group_id: group)
    monkeypatch.setattr(gen_profile.common, "ASSETS", _FakeProfileAssets())
    monkeypatch.setattr(gen_profile, "_exists", lambda _path: True)

    result = gen_profile._build_normal_honor({"is_main_honor": True}, 1, 4, None)

    assert result is not None
    assert result["group_type"] == "event"
    assert result["honor_img_path"] == "region/honor/event_bg/degree_main.png"
    assert result["rank_img_path"] == "region/honor/event_rank/rank_main.png"
    assert result["frame_img_path"] == "region/honor_frame/event_frame/frame_degree_m_3.png"
    assert result["scroll_img_path"] == "region/honor/event_rank/scroll.png"
    assert result["fc_or_ap_level"] == "4"


def test_build_normal_honor_omits_rank_one_birthday_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    info = {"groupId": 10, "assetbundleName": "honor_bg_birthday_test", "honorRarity": "", "levels": []}
    group = {"honorType": "birthday", "backgroundAssetbundleName": "", "frameName": ""}
    monkeypatch.setattr(gen_profile, "_honor_by_id", lambda: {1: info})
    monkeypatch.setattr(gen_profile, "_honor_group", lambda _group_id: group)
    monkeypatch.setattr(gen_profile.common, "ASSETS", _FakeProfileAssets())
    monkeypatch.setattr(gen_profile, "_exists", lambda _path: True)

    result = gen_profile._build_normal_honor({"is_main_honor": False}, 1, 1, None)

    assert result is not None
    assert result["honor_type"] == "birthday"
    assert "frame_img_path" not in result


def test_build_music_counts_uses_clear_rows_or_first_result_per_music() -> None:
    clear_rows = [
        {"musicDifficultyType": "MASTER", "liveClear": 10, "fullCombo": 8, "allPerfect": 3},
    ]
    clear_counts = gen_profile._build_music_counts({"userMusicDifficultyClearCounts": clear_rows})
    assert next(item for item in clear_counts if item["difficulty"] == "master") == {
        "difficulty": "master",
        "clear": 10,
        "fc": 8,
        "ap": 3,
    }

    results = [
        {"musicDifficultyType": "master", "musicId": 1, "fullComboFlg": True},
        {"musicDifficultyType": "master", "musicId": 1, "fullPerfectFlg": True},
        {"musicDifficultyType": "master", "musicId": 2, "fullPerfectFlg": True},
    ]
    result_counts = gen_profile._build_music_counts({"userMusicResults": results})
    assert next(item for item in result_counts if item["difficulty"] == "master") == {
        "difficulty": "master",
        "clear": 2,
        "fc": 1,
        "ap": 1,
    }


def test_build_inventory_items_preserves_resource_order(monkeypatch: pytest.MonkeyPatch) -> None:
    metadata = {
        "materials": {1: {"name": "Material", "seq": 10}},
        "gachaTickets": {2: {"name": "Gacha", "assetbundleName": "gacha", "seq": 20}},
        "practiceTickets": {3: {"name": "Practice", "exp": 100}},
        "skillPracticeTickets": {4: {"name": "Skill", "exp": 200}},
        "gachaCeilItems": {5: {"name": "Ceil", "assetbundleName": "ceil", "seq": 30}},
        "mysekaiMaterials": {6: {"name": "MySekai", "iconAssetbundleName": "mysekai", "seq": 40}},
        "boostItems": {7: {"name": "Boost", "recoveryValue": 5, "seq": 50}},
    }
    monkeypatch.setattr(gen_profile, "_meta_by_id", lambda table: metadata[table])
    monkeypatch.setattr(gen_profile.common, "ASSETS", _FakeProfileAssets())
    suite = {
        "userGamedata": {"coin": 10},
        "userChargedCurrency": {"free": 20},
        "userMaterials": [{"materialId": 1, "quantity": 1}, {"materialId": 0, "quantity": 99}],
        "userGachaTickets": [{"gachaTicketId": 2, "quantity": 2}],
        "userPracticeTickets": [{"practiceTicketId": 3, "quantity": 3}],
        "userSkillPracticeTickets": [{"skillPracticeTicketId": 4, "quantity": 4}],
        "userGachaCeilItems": [{"gachaCeilItemId": 5, "quantity": 5}],
        "userMysekaiMaterials": [{"mysekaiMaterialId": 6, "quantity": 6}],
        "userBoostItems": [{"boostItemId": 7, "quantity": 7}],
    }

    items = gen_profile._build_inventory_items(suite)

    assert [item["resource_type"] for item in items] == [
        "coin",
        "jewel",
        "material",
        "gacha_ticket",
        "practice_ticket",
        "skill_practice_ticket",
        "gacha_ceil_item",
        "mysekai_material",
        "boost_item",
    ]
    assert items[-1]["recovery_value"] == 5


def test_render_skill_detail_handles_effect_character_and_invalid_placeholders(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeMasterData:
        @staticmethod
        def character_by_id() -> dict[int, dict]:
            return {39: {"firstName": "初音", "givenName": "未来"}}

    monkeypatch.setattr(gen_card, "MD", FakeMasterData())
    skill = {
        "description": "{{1;v}}/{{1,2;v}}/{{1;c}}/{{9;v}}/{{bad;v}}/{{1;v;extra}}",
        "skillEffects": [
            {"id": 1, "skillEffectDetails": [{"activateEffectValue": 10}]},
            {"id": 2, "skillEffectDetails": [{"activateEffectValue": 5}]},
        ],
    }

    assert gen_card.render_skill_detail(skill, 39) == "10/15/初音未来/?/{{bad;v}}/{{1;v;extra}}"


def test_card_detail_event_keeps_last_attr_and_unique_unit(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeMasterData:
        @staticmethod
        def event_id_by_card() -> dict[int, int]:
            return {7: 10}

        @staticmethod
        def event_by_id() -> dict[int, dict]:
            return {
                10: {
                    "id": 10,
                    "name": "Event",
                    "startAt": 100,
                    "aggregateAt": 200,
                    "assetbundleName": "event_bundle",
                }
            }

        @staticmethod
        def get(table: str) -> list[dict]:
            return {
                "eventDeckBonuses": [
                    {"eventId": 10, "cardAttr": "cute", "gameCharacterUnitId": 5},
                    {"eventId": 10, "cardAttr": "cool", "gameCharacterUnitId": 5},
                ],
                "gameCharacterUnits": [{"id": 5, "unit": "light_sound"}],
            }[table]

    monkeypatch.setattr(gen_card, "MD", FakeMasterData())
    monkeypatch.setattr(gen_card, "event_banner_character_id", lambda event_id: 39)

    event_info, asset_paths = gen_card._card_detail_event(7)

    assert event_info["bonus_attr"] == "cool"
    assert event_info["unit"] == "light_sound"
    assert event_info["banner_cid"] == 39
    assert asset_paths.keys() == {
        "event_attr_icon_path",
        "event_unit_icon_path",
        "event_chara_icon_path",
    }
    assert gen_card._card_detail_event(99) == (None, {})


def test_build_distribution_preserves_owned_character_and_attribute_ratios() -> None:
    items = [
        {"has_card": True, "card": {"character_id": 1, "attr": "cute"}},
        {"has_card": False, "card": {"character_id": 1, "attr": "cool"}},
        {"has_card": True, "card": {"character_id": 2, "attr": "unexpected"}},
    ]

    distribution = gen_card.build_distribution(
        items,
        icon_paths={1: "one.png", 2: "two.png"},
        color_codes={1: "#111111", 2: "#222222"},
        owned_data=True,
    )

    assert distribution["total_count"] == 3
    assert distribution["owned_count"] == 2
    assert distribution["max_character_bar_count"] == 1
    assert [stat["share"] for stat in distribution["character_stats"]] == [0.5, 0.5]
    stats_by_attr = {stat["attr"]: stat for stat in distribution["attribute_stats"]}
    assert stats_by_attr["cute"]["bar_count"] == 1
    assert stats_by_attr["cool"]["bar_count"] == 0
    assert stats_by_attr["unknown"]["bar_count"] == 1
    assert stats_by_attr["unknown"]["character_stats"][0]["icon_path"] == "two.png"


def test_inline_resource_image_paths_only_enriches_resolvable_file_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    class Probe:
        @staticmethod
        def resource_path(row: dict):
            return Path("/resolved") / row["fileName"] if row["fileName"] != "missing" else None

    monkeypatch.setattr(gen_custom_profile, "_request_path", lambda path: f"request:{path.name}")
    rows = [
        {"fileName": "shape.png"},
        {"fileName": "missing"},
        {"name": "no-file"},
        "not-a-row",
    ]

    gen_custom_profile._inline_resource_image_paths(Probe(), rows)
    assert rows[0]["imagePath"] == "request:shape.png"
    assert "imagePath" not in rows[1]
    mapping = {"value": 1}
    gen_custom_profile._inline_resource_image_paths(Probe(), mapping)
    assert mapping == {"value": 1}


def test_validated_honor_capture_assets_requires_exact_request_paths() -> None:
    requests = {
        "profile:2": {"background_path": "asset/a.png", "ignored": "value"},
        "profile:3": {"frame_path2": "asset/b.png", "empty_path": ""},
    }
    capture = {"required_assets": ["asset/a.png", "asset/b.png"]}

    assert gen_custom_profile._validated_honor_capture_assets(capture, requests) == capture["required_assets"]
    with pytest.raises(ValueError, match="exactly match"):
        gen_custom_profile._validated_honor_capture_assets({"required_assets": ["asset/a.png"]}, requests)
    with pytest.raises(ValueError, match="string list"):
        gen_custom_profile._validated_honor_capture_assets({"required_assets": [1]}, requests)


def test_stage_honor_capture_assets_copies_missing_public_assets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    raw_path = "asset/cn-assets/startapp/honor/honor_bg_test/file.png"
    source = tmp_path / "source.png"
    target = tmp_path / "nested" / "target.png"
    source.write_bytes(b"asset")
    monkeypatch.setattr(gen_custom_profile, "_captured_asset_pair", lambda overlay, raw: (source, target))

    gen_custom_profile._stage_honor_capture_assets([raw_path], tmp_path, "cn")

    assert target.read_bytes() == b"asset"
    with pytest.raises(ValueError, match="region does not match"):
        gen_custom_profile._stage_honor_capture_assets([raw_path], tmp_path, "jp")


@pytest.mark.parametrize("region", ["", "cn-1", "../cn"])
def test_capture_region_rejects_invalid_values(region: str) -> None:
    with pytest.raises(ValueError, match="region is invalid"):
        gen_custom_profile._capture_region({"region": region})


def test_event_rank_by_event_prefers_results_and_fills_missing_embedded_ranks() -> None:
    suite = {
        "userEventResults": [{"eventId": 1, "rank": 10}],
        "userEvents": [
            {"eventId": 1, "rank": 20},
            {"eventId": 2, "rank": 30},
            {"eventId": 0, "rank": 40},
            {"eventId": 3, "rank": 0},
        ],
    }

    assert gen_deck_event._event_rank_by_event(suite) == {1: 10, 2: 30}


def test_regular_event_history_applies_exact_rank_over_tier_and_synthesizes_missing_rows() -> None:
    events = {
        event_id: {
            "id": event_id,
            "name": f"Event {event_id}",
            "startAt": event_id * 100,
            "closedAt": event_id * 100 + 50,
            "eventType": "marathon",
            "assetbundleName": f"event_{event_id}",
        }
        for event_id in (1, 2, 3)
    }
    suite = {"userEvents": [{"eventId": 1, "rank": 20, "eventPoint": 123}, {"eventId": 99}]}

    rows = gen_deck_event._regular_event_history(
        suite,
        events,
        display_by_event={1: 100, 2: 200},
        rank_by_event={1: 10, 3: 30},
    )

    rows_by_id = {row["id"]: row for row in rows}
    assert rows_by_id[1]["rank"] == 10
    assert "rank_display" not in rows_by_id[1]
    assert rows_by_id[1]["event_point"] == 123
    assert rows_by_id[2]["rank_display"] == "T200"
    assert rows_by_id[3]["rank"] == 30


def test_best_world_bloom_tier_uses_smallest_matching_closed_reward_range() -> None:
    chapter = {"eventId": 7, "gameCharacterId": 39, "chapterEndAt": 100}
    ranges = {
        (7, 39): [
            {"toRank": 100, "resourceBoxId": 1},
            {"toRank": 50, "resourceBoxId": 2},
            {"toRank": 10, "resourceBoxId": 3},
        ]
    }

    assert (
        gen_deck_event._best_world_bloom_tier(
            chapter,
            now=100,
            honor_ids={11, 22},
            box_honors={1: (11,), 2: (22,), 3: (99,)},
            chapter_ranges=ranges,
        )
        == 50
    )
    assert (
        gen_deck_event._best_world_bloom_tier(
            chapter,
            now=99,
            honor_ids={11},
            box_honors={1: (11,)},
            chapter_ranges=ranges,
        )
        == 0
    )


def test_card_event_bonus_combines_best_matching_deck_and_card_bonus(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeMasterData:
        @staticmethod
        def get(table: str) -> list[dict]:
            return {
                "gameCharacterUnits": [
                    {"id": 1, "gameCharacterId": 21, "unit": "unit_a"},
                    {"id": 2, "gameCharacterId": 21, "unit": "unit_b"},
                ],
                "eventDeckBonuses": [
                    {"eventId": 7, "gameCharacterUnitId": 1, "bonusRate": 20.0},
                    {"eventId": 7, "gameCharacterUnitId": 2, "bonusRate": 90.0},
                    {"eventId": 7, "cardAttr": "cute", "bonusRate": 10.0},
                    {"eventId": 7, "cardAttr": "cool", "bonusRate": 80.0},
                    {"eventId": 8, "cardAttr": "cute", "bonusRate": 100.0},
                ],
                "eventCards": [{"eventId": 7, "cardId": 100, "bonusRate": 15.0}],
            }[table]

    monkeypatch.setattr(gen_deck_event, "MD", FakeMasterData())
    gen_deck_event._gcu_by_id.cache_clear()

    card = {"id": 100, "characterId": 21, "attr": "cute", "supportUnit": "unit_a"}
    assert gen_deck_event._card_event_bonus(card, 7) == 35.0

    gen_deck_event._gcu_by_id.cache_clear()


def test_music_payloads_preserve_master_and_append_levels(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = {
        "master": {"playLevel": 29, "isPlus": True, "totalNoteCount": 898},
        "append": {"playLevel": 31, "isPlus": True, "totalNoteCount": 1159},
        "expert": {"playLevel": 25, "totalNoteCount": 726},
    }
    monkeypatch.setattr(gen_music_score, "_difficulty_map", lambda: {134: rows})
    assert gen_music_score._play_level(134, "expert") == (25, False)
    assert gen_music_score._play_level(134, "master") == (29, True)
    info = gen_music_score._difficulty_info(134)
    assert info["level"] == [0, 0, 0, 25, 29, 31]
    assert info["is_plus"] == [False, False, False, False, True, True]
    assert info["note_count"][-2:] == [898, 1159]
