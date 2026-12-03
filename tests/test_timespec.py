import pytest

from pixecho.core.errors import PixechoError
from pixecho.core.timespec import Delay, parse_delay


def test_seconds():
    delay = parse_delay("0.5s")
    assert delay == Delay(0.5, "s")
    assert delay.to_frames(24) == 12
    assert delay.to_frames(30) == 15


def test_frames():
    delay = parse_delay("12f")
    assert delay == Delay(12, "f")
    # A frame count does not depend on the frame rate.
    assert delay.to_frames(24) == 12
    assert delay.to_frames(60) == 12


@pytest.mark.parametrize(
    "text, fps, frames",
    [
        ("1s", 25, 25),
        ("2S", 30, 60),
        (" 0.3s ", 30, 9),
        (".5s", 30, 15),
        ("1F", 30, 1),
        ("0.5s", 29.97, 15),
        ("0.1s", 24, 2),  # 2.4 rounds to 2
    ],
)
def test_variants(text, fps, frames):
    assert parse_delay(text).to_frames(fps) == frames


def test_short_seconds_never_round_to_zero_frames():
    assert parse_delay("0.001s").to_frames(30) == 1


@pytest.mark.parametrize("text", ["", "12", "0.5", "abc", "5m", "-1s", "1.5f", "0f", "0s", "s"])
def test_invalid(text):
    with pytest.raises(PixechoError):
        parse_delay(text)
