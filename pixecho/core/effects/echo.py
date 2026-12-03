"""Echo in the time domain.

Every pixel channel is treated as its own one-dimensional signal x[n], where n
is the frame number.

    feedforward:  y[n] = x[n] + sum_{i=1..N} k^i * x[n - i*d]
    feedback:     y[n] = x[n] + k * y[n - d]
    dry/wet:      out[n] = (1 - mix) * x[n] + mix * y[n]

Both variants only look backwards, so the effect keeps a ring buffer of past
frames per colour channel and never needs the whole video:

* feedforward stores the last N*d *input* frames (in the input's dtype, so
  uint8 frames from the decoder cost 1 byte per sample);
* feedback stores the last d *output* frames y (float32, unclipped).
"""

from __future__ import annotations

import numpy as np

from pixecho.core.effects.base import Effect
from pixecho.core.errors import PixechoError
from pixecho.core.timespec import Delay, parse_delay
from pixecho.core.video_io import VideoInfo

MODES = ("feedforward", "feedback")
RANGE_MODES = ("scale", "clip")
PREFILL_MODES = ("first", "zero")

DelayLike = int | str | Delay


def _as_delay(value: DelayLike) -> Delay:
    if isinstance(value, Delay):
        return value
    if isinstance(value, str):
        return parse_delay(value)
    if isinstance(value, (int, np.integer)) and not isinstance(value, bool):
        if value < 1:
            raise PixechoError(f"Delay must be at least 1 frame, got {value}.")
        return Delay(float(value), "f")
    raise PixechoError(f"Unsupported delay value: {value!r}")


def echo_gain(mode: str, decay: float, repeats: int) -> float:
    """Gain of y relative to x for a constant signal (the worst case for x >= 0)."""
    if mode == "feedback":
        return 1.0 / (1.0 - decay)
    return sum(decay**i for i in range(repeats + 1))


class EchoEffect(Effect):
    """Echo along the time axis, with optional per-channel delays.

    Parameters
    ----------
    delay:
        Delay d. An int is a frame count; a string such as "0.5s" or "12f" (or a
        Delay) is resolved in setup() once the frame rate is known.
    decay:
        Attenuation k of each repeat, 0 < k < 1.
    mode:
        "feedforward" (N repeats) or "feedback" (infinite decaying echo).
    repeats:
        N, the number of repeats in feedforward mode. Ignored in feedback mode.
    mix:
        Dry/wet balance, 0 (original only) .. 1 (full echo).
    range_mode:
        "scale" divides the result by the total gain so brightness never
        overflows; "clip" keeps the raw sum and cuts it at 0..255.
    delay_r, delay_g, delay_b:
        Per-channel overrides of `delay`.
    prefill:
        What the signal is assumed to be before the first frame. "first"
        behaves as if the first frame had been showing forever (no fade-in at
        the start); "zero" assumes black, the textbook initial condition.
    """

    name = "echo"

    def __init__(
        self,
        delay: DelayLike = "0.3s",
        decay: float = 0.6,
        *,
        mode: str = "feedforward",
        repeats: int = 4,
        mix: float = 1.0,
        range_mode: str = "scale",
        delay_r: DelayLike | None = None,
        delay_g: DelayLike | None = None,
        delay_b: DelayLike | None = None,
        prefill: str = "first",
    ):
        if mode not in MODES:
            raise PixechoError(f"Unknown echo mode {mode!r}; choose from {MODES}.")
        if range_mode not in RANGE_MODES:
            raise PixechoError(f"Unknown range mode {range_mode!r}; choose from {RANGE_MODES}.")
        if prefill not in PREFILL_MODES:
            raise PixechoError(f"Unknown prefill {prefill!r}; choose from {PREFILL_MODES}.")
        if not 0.0 < decay < 1.0:
            raise PixechoError(f"Decay must be between 0 and 1 (exclusive), got {decay}.")
        if not 0.0 <= mix <= 1.0:
            raise PixechoError(f"Mix must be between 0 and 1, got {mix}.")
        if repeats < 1:
            raise PixechoError(f"Repeats must be at least 1, got {repeats}.")

        self.mode = mode
        self.decay = float(decay)
        self.repeats = int(repeats)
        self.mix = float(mix)
        self.range_mode = range_mode
        self.prefill = prefill

        common = _as_delay(delay)
        self.delays: tuple[Delay, Delay, Delay] = tuple(
            common if override is None else _as_delay(override)
            for override in (delay_r, delay_g, delay_b)
        )

        #: Gain of y for a constant signal, and of the final dry/wet mix.
        self.gain = echo_gain(mode, self.decay, self.repeats)
        self.total_gain = (1.0 - self.mix) + self.mix * self.gain

        norm = 1.0 / self.total_gain if range_mode == "scale" else 1.0
        self._norm = np.float32(norm)
        # out = norm * ((1-mix)*x + mix*y). Substituting y = x + wet gives
        # out = norm*x + (norm*mix)*wet, so the mix folds into the tap weights.
        self._tap_weights = [
            np.float32(norm * self.mix * self.decay**i) for i in range(1, self.repeats + 1)
        ]
        self._k = np.float32(self.decay)
        self._dry = np.float32(norm * (1.0 - self.mix))
        self._wet = np.float32(norm * self.mix)

        self._frame_delays: tuple[int, ...] | None = None
        if all(d.unit == "f" for d in self.delays):
            self._frame_delays = tuple(d.to_frames(0) for d in self.delays)
        self._buffers: list[np.ndarray] | None = None
        self._tmp: np.ndarray | None = None
        self._n = 0

    # -- setup -------------------------------------------------------------

    def setup(self, info: VideoInfo) -> None:
        self._frame_delays = tuple(d.to_frames(info.fps_float) for d in self.delays)
        self.reset()

    def reset(self) -> None:
        self._buffers = None
        self._tmp = None
        self._n = 0

    @property
    def frame_delays(self) -> tuple[int, ...]:
        """Delays of the R, G and B channels in frames."""
        if self._frame_delays is None:
            raise PixechoError(
                "Delays given in seconds need the frame rate: call setup(info) first."
            )
        return self._frame_delays

    def _buffer_lengths(self) -> tuple[int, ...]:
        if self.mode == "feedback":
            return self.frame_delays
        return tuple(self.repeats * d for d in self.frame_delays)

    def memory_bytes(self, info: VideoInfo) -> int:
        delays = tuple(d.to_frames(info.fps_float) for d in self.delays)
        if self.mode == "feedback":
            frames, sample_bytes = sum(delays), 4  # float32 outputs
        else:
            frames, sample_bytes = self.repeats * sum(delays), 1  # uint8 inputs
        return frames * info.width * info.height * sample_bytes

    # -- processing --------------------------------------------------------

    def _allocate(self, frame: np.ndarray) -> None:
        height, width = frame.shape[:2]
        dtype = np.float32 if self.mode == "feedback" else frame.dtype
        self._buffers = []
        for channel, length in enumerate(self._buffer_lengths()):
            buffer = np.zeros((length, height, width), dtype=dtype)
            if self.prefill == "first":
                # Steady state of a signal that has always equalled the first
                # frame: x itself for the input history, x*gain for the outputs.
                if self.mode == "feedback":
                    buffer[:] = frame[..., channel] * np.float32(self.gain)
                else:
                    buffer[:] = frame[..., channel]
            self._buffers.append(buffer)
        self._tmp = np.empty((height, width), dtype=np.float32)

    def process(self, frame: np.ndarray) -> np.ndarray:
        if frame.ndim != 3 or frame.shape[2] != 3:
            raise PixechoError(f"Expected a frame of shape (H, W, 3), got {frame.shape}.")
        if self._buffers is None:
            self._allocate(frame)
        out = np.empty(frame.shape, dtype=np.float32)
        step = self._feedback if self.mode == "feedback" else self._feedforward
        for channel, delay in enumerate(self.frame_delays):
            step(frame[..., channel], out[..., channel], self._buffers[channel], delay)
        if self.range_mode == "clip":
            np.clip(out, 0.0, 255.0, out=out)
        self._n += 1
        return out

    def _feedforward(self, x: np.ndarray, out: np.ndarray, history: np.ndarray, delay: int) -> None:
        """out = norm * (x + mix * sum_i k^i * x[n - i*d]); history holds past inputs."""
        length = history.shape[0]  # N * d
        tmp = self._tmp
        np.multiply(x, self._norm, out=out, dtype=np.float32, casting="unsafe")
        for i, weight in enumerate(self._tap_weights, start=1):
            past = history[(self._n - i * delay) % length]
            np.multiply(past, weight, out=tmp, dtype=np.float32, casting="unsafe")
            out += tmp
        # The slot of the oldest frame, x[n - N*d], was read above; reuse it.
        history[self._n % length] = x

    def _feedback(self, x: np.ndarray, out: np.ndarray, history: np.ndarray, delay: int) -> None:
        """y = x + k * y[n - d]; out = norm * ((1-mix)*x + mix*y); history holds past y."""
        slot = history[self._n % delay]  # holds y[n - d], becomes y[n] in place
        slot *= self._k
        slot += x
        tmp = self._tmp
        np.multiply(slot, self._wet, out=out)
        np.multiply(x, self._dry, out=tmp, dtype=np.float32, casting="unsafe")
        out += tmp
