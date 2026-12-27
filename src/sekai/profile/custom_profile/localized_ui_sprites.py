"""Region-specific UI sprites of the custom-profile card prefabs.

label_mark_leader_{L,S}_pk (the Deck leader ribbon) carries the leader wording, so every
client ships its own. Render nodes keep one copy under static_images/customprofile (the CN
"队长" ribbon). A file under static_images/customprofile/<region>/ wins; otherwise a region
listed here uses its embedded copy (JP 7.1.0 CommonAtlas, "リーダー"); otherwise the shared file.
"""

from __future__ import annotations

import base64
from functools import cache

LOCALIZED_UI_SPRITE_NAMES = frozenset({"label_mark_leader_L_pk", "label_mark_leader_S_pk"})

_SPRITES: dict[tuple[str, str], str] = {
    ("jp", "label_mark_leader_L_pk"): (
        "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"
    ),
    ("jp", "label_mark_leader_S_pk"): (
        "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"
    ),
}


def has_localized_ui_sprite(region: str, name: str) -> bool:
    return (region, name) in _SPRITES


@cache
def localized_ui_sprite_png(region: str, name: str) -> bytes | None:
    data = _SPRITES.get((region, name))
    return None if data is None else base64.b64decode(data)
