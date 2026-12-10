"""Accepted Pillow-vs-Skia pixel-diff ceilings for the real parity fixtures.

The ordinary budgets were derived from ``out/parity-sweep-real/results.json`` (the three JP 7.0.0
MySekai views — shop, bulk harvest, blueprint term — from ``out/parity-sweep-jp700``):

* mean: ``max(0.25, accepted_mean * 1.15 + 0.1)``

The MySekai resource / map / door-upgrade rows were re-derived from ``out/parity-sweep-mysekai-ui``
after the 2026-09 MySekai UI refresh (marker collision leaders on the maps, chip-heavy gate table).
The resource row was re-derived again from ``out/parity-sweep-msa-redesign`` after the 2026-11 redesign
(two-column site cards: the same content on two thirds of the height, so text and icon edges are a
larger share of the page; accepted mean=2.657/p99=52). The map rows still fit their 2026-09 budgets.
The shop row was re-derived from ``out/parity-sweep-mysekai-redesign`` after the 2026-12 pass over the
remaining MySekai views (shop tiles lost a text row, so the same content sits on a shorter page;
accepted mean=2.591/p99=63). Every other MySekai row still fits its earlier budget.
The ``sk_*_rich`` rows (``layout=rich``: the query and check-room pages from ``out/parity-sweep-sk-rich``,
the check-water-meter and player-trace pages from ``out/parity-sweep-sk-rich2``) were measured on a
development machine whose masterdata snapshot lacks the fixture events (stand-in events were used):
re-derive them from the canonical fixtures before relying on them as a release gate.
* p99: ``min(255, accepted_p99 * 1.05 + 2)``

Values are rounded upward (mean to 0.001, p99 to 0.1). Custom-profile variants
retain a wider mean budget for transformed layers. The collections fixture has a
separately calibrated p99 ceiling for its dense 23–31 px native Rodin text and
26-cell rank grid; its accepted native-pure baseline is mean=1.307/p99=37. The symbol/stamps fixtures are
not captured yet, but still need an explicit budget before they can enter the
strict gate.
"""

from __future__ import annotations

PARITY_BUDGETS: dict[str, tuple[float, float]] = {
    "card_detail": (5.330, 144.8),
    "card_list": (4.137, 71.3),
    "card_box": (5.678, 117.5),
    "chart": (0.250, 2.0),
    "costume_list": (3.822, 78.7),
    "costume_detail": (2.652, 47.2),
    "deck_recommend": (4.096, 100.7),
    "education_challenge_live": (4.370, 113.3),
    "education_power_bonus": (6.009, 129.9),
    "education_area_item": (3.608, 60.8),
    "education_bonds": (4.904, 140.6),
    "education_leader_count": (4.045, 115.4),
    "education_character_mission_overview": (5.610, 152.2),
    "education_character_mission_all": (3.207, 38.8),
    "event_list": (0.934, 12.5),
    "event_detail": (1.906, 19.9),
    "event_record": (5.052, 139.6),
    "event_planner": (3.798, 94.4),
    "gacha_list": (9.154, 134.3),
    "gacha_detail": (5.347, 140.6),
    "honor": (26.927, 247.7),
    "honor_bonds": (31.541, 255.0),
    "honor_birthday": (22.298, 227.8),
    "honor_fcap": (18.513, 255.0),
    "inventory_list": (4.024, 85.0),
    "misc_alias_list": (3.514, 69.2),
    "misc_alias_list_character": (2.869, 48.2),
    "misc_chara_birthday": (11.254, 198.4),
    "help_render": (0.758, 4.1),
    "music_detail": (3.578, 85.0),
    "music_brief_list": (2.916, 38.8),
    "music_list": (3.660, 38.8),
    "music_progress": (2.870, 44.0),
    "music_rewards_detail": (2.874, 46.1),
    "music_rewards_basic": (5.505, 128.0),
    "mysekai_resource": (3.156, 56.6),
    "mysekai_map": (1.822, 23.0),
    "mysekai_map_multi": (1.986, 29.3),
    "mysekai_fixture_list": (5.677, 116.5),
    "mysekai_fixture_detail": (4.512, 104.9),
    "mysekai_door_upgrade": (4.690, 112.3),
    "mysekai_music_record": (6.432, 119.6),
    "mysekai_talk_list": (3.675, 76.6),
    "mysekai_housing_competition": (1.912, 40.9),
    # Full 58-recipe, blueprint and diamond fixtures: maximum accepted mean=1.052 / p99=9.
    "mysekai_convert_recipes": (1.310, 11.5),
    "mysekai_shop": (3.080, 68.2),
    "mysekai_bulk_harvest": (3.480, 74.5),
    "mysekai_blueprint_term": (3.653, 94.4),
    "profile": (2.514, 32.5),
    # Fully transparent canvas: the shadowed white watermark has nothing under it, so the two
    # backends' anti-aliased text edges differ in alpha as well as colour (p99 is all watermark;
    # flattened over white the page is mean 3.8 / p99 94).
    "profile_info_panel": (7.839, 255.0),
    "custom_profile_card": (2.000, 25.0),
    "custom_profile_card_collections": (2.000, 40.9),
    "custom_profile_card_symbol": (2.000, 25.0),
    "custom_profile_card_stamps": (2.000, 25.0),
    "score_control": (4.565, 57.7),
    "score_custom_room": (4.935, 100.7),
    "score_music_meta": (9.781, 191.0),
    "score_music_board": (3.458, 69.2),
    "sk_line": (4.032, 79.7),
    "sk_line_predict": (3.973, 71.3),
    "sk_query": (13.756, 223.6),
    "sk_check_room": (10.449, 178.4),
    "sk_check_room_multi": (16.769, 235.1),
    "sk_query_rich": (4.259, 78.7),
    "sk_check_room_rich": (4.603, 88.1),
    "sk_check_room_multi_rich": (4.188, 81.8),
    "sk_csb": (8.820, 181.6),
    "sk_csb_large": (14.853, 244.6),
    "sk_csb_rich": (6.994, 156.4),
    "sk_speed": (4.090, 76.6),
    "sk_speed_daily": (4.131, 77.7),
    "sk_player_trace": (0.693, 7.3),
    "sk_player_trace_rich": (1.360, 19.9),
    "sk_rank_trace": (0.703, 7.3),
    "sk_winrate": (5.942, 107.0),
    "stamp_list": (6.555, 130.1),
    "vlive_list": (1.002, 9.4),
    # Calibrated on the JP 7.0.0 solo-live fixture (26 icon rows + reward icons: mean=4.870/p99=145);
    # the pre-7.0.0 fallback fixture measured mean=3.306/p99=94.
    "vlive_detail": (5.701, 154.3),
}

# Synthetic branch fixtures keep their parent endpoint ceilings; no budget is widened.
PARITY_BUDGETS.update(
    {
        "costume_detail_preview": PARITY_BUDGETS["costume_detail"],
        "costume_detail_preview_webp": PARITY_BUDGETS["costume_detail"],
        "gacha_list_missing_assets": PARITY_BUDGETS["gacha_list"],
        "gacha_detail_missing_assets": PARITY_BUDGETS["gacha_detail"],
        "custom_profile_card_rotated_decorative": PARITY_BUDGETS["custom_profile_card"],
        "custom_profile_card_rotated_characters": PARITY_BUDGETS["custom_profile_card"],
        "custom_profile_card_font_fallback": PARITY_BUDGETS["custom_profile_card"],
        "custom_profile_card_static_missing_glyphs": PARITY_BUDGETS["custom_profile_card"],
        "custom_profile_card_honor_deck_resized": PARITY_BUDGETS["custom_profile_card"],
        "custom_profile_card_static_text": PARITY_BUDGETS["custom_profile_card"],
        "custom_profile_card_decorative_text": PARITY_BUDGETS["custom_profile_card"],
        "custom_profile_card_outlined_text": PARITY_BUDGETS["custom_profile_card"],
    }
)
