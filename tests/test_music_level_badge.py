from PIL import ImageChops
import pytest

from src.sekai.base.plot import Canvas, Frame, TextBox
from src.sekai.music.level_badge import music_level_box


@pytest.mark.parametrize(
    ("label", "font_size", "size"),
    [
        ("7", 18, None),
        ("29", 18, None),
        ("37", 18, None),
        ("MASTER 29", 20, None),
        ("29", 20, (90, 40)),
        ("29", 24, (52, 40)),
        ("31", 24, (52, 48)),
        ("33", 32, (64, 64)),
        ("37", 34, (68, 58)),
    ],
)
def test_plus_overlays_the_top_right_without_moving_the_centered_level(label, font_size, size):
    with Canvas() as plain_canvas:
        plain = music_level_box(label, font_size, size)
    with Canvas() as marked_canvas:
        marked = music_level_box(f"{label}+", font_size, size)

    assert isinstance(plain, TextBox)
    assert isinstance(marked, Frame)
    number, mark = marked.items
    assert number._get_lines() == plain._get_lines() == [label]
    assert number.style.size == plain.style.size == font_size
    assert mark._get_lines() == ["+"]
    assert 0.5 * font_size <= mark.style.size <= 0.67 * font_size
    assert marked._get_self_size() == plain._get_self_size()
    if size:
        assert marked._get_self_size() == size

    # Compare the actual glyphs, including the padding on content-sized badges.
    digits = plain_canvas.get_img_sync().getchannel("A")
    combined = marked_canvas.get_img_sync().getchannel("A")
    width, height = digits.size
    left, top, right, bottom = digits.getbbox()
    assert abs((left + right) / 2 - width / 2) <= 1.5
    assert abs((top + bottom) / 2 - height / 2) <= 1.5
    assert ImageChops.subtract(digits, combined).getbbox() is None
    x0, y0, x1, y1 = ImageChops.subtract(combined, digits).getbbox()
    assert width * 0.6 < x0 < x1 < width
    assert 0 < y0 < y1 <= height / 2
    assert x0 >= right or y1 <= top


def test_oversized_custom_level_keeps_plain_clipping_and_separate_corner_mark():
    size = (68, 58)
    plain = music_level_box("123456", 34, size, overflow="clip")
    badge = music_level_box("123456+", 34, size, overflow="clip")
    number, mark = badge.items
    assert number._get_lines() == plain._get_lines()
    assert badge._get_self_size() == number._get_self_size() == size
    assert mark._get_lines() == ["+"]
