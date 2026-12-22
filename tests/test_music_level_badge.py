import pytest

from src.sekai.base.plot import HSplit, TextBox
from src.sekai.music.level_badge import music_level_box


@pytest.mark.parametrize(
    ("label", "font_size", "size"),
    [
        ("29", 18, None),
        ("MASTER 29", 20, None),
        ("29", 20, (90, 44)),
        ("29", 24, (52, 40)),
        ("31", 24, (52, 48)),
        ("33", 32, (64, 64)),
        ("37", 34, (68, 58)),
    ],
)
def test_plus_is_a_small_raised_suffix_without_shrinking_the_digits(label, font_size, size):
    plain = music_level_box(label, font_size, size)
    raised = music_level_box(f"{label}+", font_size, size)
    assert isinstance(plain, TextBox)
    assert isinstance(raised, HSplit)
    number, mark = raised.items
    assert number._get_lines() == plain._get_lines() == [label]
    assert number.style.size == plain.style.size == font_size
    assert mark._get_lines() == ["+"]
    assert 0.5 * font_size <= mark.style.size <= 0.67 * font_size
    assert raised.sep >= 0
    assert raised.item_valign == "t"
    assert mark.text_offset_y < 0
    assert raised._get_self_size()[1] == plain._get_self_size()[1]
    if size:
        assert raised._get_self_size() == size
        assert raised._get_content_size()[0] + 2 * raised.h_padding <= size[0]


def test_oversized_custom_level_stays_within_its_badge():
    badge = music_level_box("123456+", 34, (68, 58), overflow="clip")
    number, mark = badge.items
    assert badge._get_self_size() == (68, 58)
    assert badge.sep >= 0
    mark_x = badge.h_padding + badge._get_content_pos()[0] + number._get_self_size()[0] + badge.sep
    assert mark_x + mark._get_self_size()[0] <= 68 - badge.h_padding
    assert mark._get_lines() == ["+"]
