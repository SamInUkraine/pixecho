"""Delay values given either in seconds ("0.5s") or in frames ("12f")."""

from __future__ import annotations

import re
from dataclasses import dataclass
from numbers import Integral

from pixecho.core.errors import PixechoError

_DELAY_RE = re.compile(r"^\s*(\d+(?:\.\d*)?|\.\d+)\s*([sf])\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Delay:
    """A delay in seconds or in frames. Seconds need the frame rate to resolve."""

    value: float
    unit: str  # "s" or "f"

    def to_frames(self, fps: float) -> int:
        """Return the delay as a whole number of frames (at least 1)."""
        if self.unit == "f":
            return int(self.value)
        if fps <= 0:
            raise PixechoError("Cannot convert seconds to frames: unknown frame rate.")
        return max(1, round(self.value * fps))

    def __str__(self) -> str:
        if self.unit == "f":
            return f"{int(self.value)}f"
        return f"{self.value:g}s"


def parse_delay(text: str) -> Delay:
    """Parse "0.5s" (seconds) or "12f" (frames) into a Delay.

    The unit suffix is required: a bare number would be ambiguous.
    """
    match = _DELAY_RE.match(text)
    if not match:
        raise PixechoError(
            f"Invalid delay {text!r}: use seconds like '0.5s' or frames like '12f'."
        )
    value = float(match.group(1))
    unit = match.group(2).lower()
    if unit == "f":
        if value != int(value):
            raise PixechoError(f"Invalid delay {text!r}: frame count must be an integer.")
        if value < 1:
            raise PixechoError(f"Invalid delay {text!r}: must be at least 1 frame.")
    elif value <= 0:
        raise PixechoError(f"Invalid delay {text!r}: must be greater than zero.")
    return Delay(value, unit)


def as_delay(value: "int | str | Delay") -> Delay:
    """Accept a frame count, a string such as "0.5s" / "12f", or a Delay."""
    if isinstance(value, Delay):
        return value
    if isinstance(value, str):
        return parse_delay(value)
    if isinstance(value, Integral) and not isinstance(value, bool):
        if value < 1:
            raise PixechoError(f"A delay must be at least 1 frame, got {value}.")
        return Delay(float(value), "f")
    raise PixechoError(f"Unsupported delay value: {value!r}")
