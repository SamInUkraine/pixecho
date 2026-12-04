"""Reverb in the time domain (Schroeder / Moorer design).

Every pixel channel is a signal x[n] over the frame number n, as for the echo.
A reverb is many echoes at once: four feedback comb filters with different
delays run in parallel. Optionally (diffusion > 0) their sum goes through two
allpass filters that multiply the number of repeats.

    comb i:    c_i[n] = b_i[n - d_i]                        (delayed output)
               s_i[n] = (1 - damp) * c_i[n] + damp * s_i[n - 1]
               b_i[n] = x[n] + g_i * s_i[n]
    sum:       r0[n]  = (c_1[n] + ... + c_4[n]) / (1/(1-g_1) + ... + 1/(1-g_4))
    allpass j: v_j[n] = in[n] + a * v_j[n - m_j]
               out[n] = v_j[n - m_j] - a * v_j[n]
    mix:       y[n]   = x[n] + wet * r[n]
               scale: out[n] = y[n] / (1 + wet)
               clip:  out[n] = y[n] cut at 0..255

The comb gains follow from the decay time T (the classic RT60: the time the
tail takes to fall by 60 dB, a factor of 1000):

    g_i = 10 ^ (-3 * d_i / T)

The tail r has a gain of exactly 1 for a constant signal, so the total gain of
y is 1 + wet. Scale mode divides by it: a still image is left untouched and
only changes over time are smeared.

All history is float32: d_i frames per comb (plus one frame of damping state)
and m_j frames per allpass, for each colour channel.
"""

from __future__ import annotations

import numpy as np

from pixecho.core.effects.base import Effect
from pixecho.core.errors import PixechoError
from pixecho.core.timespec import Delay, as_delay
from pixecho.core.video_io import VideoInfo

RANGE_MODES = ("scale", "clip")
PREFILL_MODES = ("first", "zero")

#: Delays of the comb and allpass filters as fractions of `size`.
COMB_RATIOS = (0.43, 0.57, 0.77, 1.0)
ALLPASS_RATIOS = (0.15, 0.29)

DelayLike = int | str | Delay


def spaced_delays(size: int, ratios: tuple[float, ...]) -> tuple[int, ...]:
    """Scale `ratios` by `size` frames, keeping the delays distinct and >= 1.

    Distinct delays matter: two combs with the same delay are just one louder comb.
    """
    delays: list[int] = []
    for ratio in ratios:
        previous = delays[-1] if delays else 0
        delays.append(max(round(size * ratio), previous + 1))
    return tuple(delays)


def comb_gain(delay: int, decay_frames: int) -> float:
    """Feedback gain that makes a comb with this delay decay by 60 dB in decay_frames."""
    return 10.0 ** (-3.0 * delay / decay_frames)


class ReverbEffect(Effect):
    """Reverb along the time axis: a dense, smoothly fading trail.

    Parameters
    ----------
    decay_time:
        T, how long the tail takes to fade by 60 dB (to 1/1000). An int is a
        frame count; "1.5s" or "45f" (or a Delay) is resolved in setup().
    size:
        "Room size": the longest comb delay. The other delays are fixed
        fractions of it. Larger means sparser, more separated repeats.
    damping:
        0 .. <1. Low-pass inside the feedback loops: each repeat is blurred in
        time a little more than the previous one. 0 keeps repeats sharp.
    diffusion:
        0 .. <1. Gain `a` of the allpass filters; 0 (the default) switches
        them off. Higher values break every repeat into a denser, more even
        cloud that builds up later, so the trail detaches from the object.
    wet:
        Level of the tail relative to the original, >= 0. 1 means the tail
        carries as much light as the original; 0 switches the effect off.
    range_mode:
        "scale" divides by the total gain 1 + wet, keeping overall brightness
        (the original is dimmed to make room for the tail); "clip" keeps the
        original at full level, adds the tail on top and cuts at 0..255.
    spread:
        Extra frames of size for G (1x) and B (2x): the tails of the three
        colour channels drift apart, giving colour fringes.
    prefill:
        History before the first frame: "first" = the first frame held
        forever (no fade-in), "zero" = black.
    """

    name = "reverb"

    def __init__(
        self,
        decay_time: DelayLike = "1.5s",
        size: DelayLike = "0.25s",
        *,
        damping: float = 0.3,
        diffusion: float = 0.0,
        wet: float = 1.0,
        range_mode: str = "scale",
        spread: int = 0,
        prefill: str = "first",
    ):
        if range_mode not in RANGE_MODES:
            raise PixechoError(f"Unknown range mode {range_mode!r}; choose from {RANGE_MODES}.")
        if prefill not in PREFILL_MODES:
            raise PixechoError(f"Unknown prefill {prefill!r}; choose from {PREFILL_MODES}.")
        if not 0.0 <= damping < 1.0:
            raise PixechoError(f"Damping must be in [0, 1), got {damping}.")
        if not 0.0 <= diffusion < 1.0:
            raise PixechoError(f"Diffusion must be in [0, 1), got {diffusion}.")
        if not wet >= 0.0:
            raise PixechoError(f"Wet level must be >= 0, got {wet}.")
        if int(spread) != spread or spread < 0:
            raise PixechoError(f"Spread must be a whole number of frames >= 0, got {spread}.")

        self.decay_time = as_delay(decay_time)
        self.size = as_delay(size)
        self.damping = float(damping)
        self.diffusion = float(diffusion)
        self.wet = float(wet)
        #: Gain of x + wet * r for a constant signal.
        self.total_gain = 1.0 + self.wet
        self.range_mode = range_mode
        self.spread = int(spread)
        self.prefill = prefill

        self._frames: tuple[int, int] | None = None  # (decay, size) in frames
        if self.decay_time.unit == "f" and self.size.unit == "f":
            self._frames = (self.decay_time.to_frames(0), self.size.to_frames(0))
        self._state: list[dict] | None = None
        self._n = 0

    # -- setup -------------------------------------------------------------

    def setup(self, info: VideoInfo) -> None:
        fps = info.fps_float
        self._frames = (self.decay_time.to_frames(fps), self.size.to_frames(fps))
        self.reset()

    def reset(self) -> None:
        self._state = None
        self._n = 0

    def _resolved(self) -> tuple[int, int]:
        if self._frames is None:
            raise PixechoError(
                "Times given in seconds need the frame rate: call setup(info) first."
            )
        return self._frames

    def layout(self, frames: tuple[int, int] | None = None) -> list[dict]:
        """Delays and gains of every filter, one dict per colour channel (R, G, B)."""
        decay, size = frames or self._resolved()
        channels = []
        for channel in range(3):
            channel_size = size + channel * self.spread
            comb_delays = spaced_delays(channel_size, COMB_RATIOS)
            channels.append({
                "comb_delays": comb_delays,
                "comb_gains": tuple(comb_gain(d, decay) for d in comb_delays),
                "allpass_delays": (
                    spaced_delays(channel_size, ALLPASS_RATIOS) if self.diffusion > 0 else ()
                ),
            })
        return channels

    def describe(self) -> str:
        decay, _ = self._resolved()
        combs = " | ".join(
            "/".join(str(d) for d in channel["comb_delays"]) for channel in self.layout()
        )
        return f"reverb, decay {decay}f, comb delays R | G | B = {combs} frames"

    def _history_frames(self, frames: tuple[int, int]) -> int:
        total = 0
        for channel in self.layout(frames):
            total += sum(channel["comb_delays"]) + sum(channel["allpass_delays"])
            if self.damping > 0:
                total += len(channel["comb_delays"])
        return total

    def memory_bytes(self, info: VideoInfo) -> int:
        fps = info.fps_float
        frames = (self.decay_time.to_frames(fps), self.size.to_frames(fps))
        return self._history_frames(frames) * info.width * info.height * 4

    # -- processing --------------------------------------------------------

    def _allocate(self, frame: np.ndarray) -> None:
        shape = frame.shape[:2]
        hold = self.prefill == "first"
        self._state = []
        for channel, plan in enumerate(self.layout()):
            x0 = frame[..., channel].astype(np.float32)
            combs = []
            for delay, gain in zip(plan["comb_delays"], plan["comb_gains"]):
                buffer = np.zeros((delay, *shape), dtype=np.float32)
                store = np.zeros(shape, dtype=np.float32) if self.damping > 0 else None
                if hold:
                    # Steady state for a signal that has always equalled x0.
                    buffer[:] = x0 / np.float32(1.0 - gain)
                    if store is not None:
                        store[:] = buffer[0]
                combs.append((delay, np.float32(gain), buffer, store))
            allpasses = []
            for delay in plan["allpass_delays"]:
                buffer = np.zeros((delay, *shape), dtype=np.float32)
                if hold:
                    buffer[:] = x0 / np.float32(1.0 - self.diffusion)
                allpasses.append((delay, buffer))
            norm = 1.0 / sum(1.0 / (1.0 - gain) for gain in plan["comb_gains"])
            self._state.append({"combs": combs, "allpasses": allpasses, "norm": np.float32(norm)})
        self._acc = np.empty(shape, dtype=np.float32)
        self._tmp = np.empty(shape, dtype=np.float32)
        self._x = np.empty(shape, dtype=np.float32)

    def process(self, frame: np.ndarray) -> np.ndarray:
        if frame.ndim != 3 or frame.shape[2] != 3:
            raise PixechoError(f"Expected a frame of shape (H, W, 3), got {frame.shape}.")
        if self._state is None:
            self._allocate(frame)
        n = self._n
        acc, tmp = self._acc, self._tmp
        damp = np.float32(self.damping)
        keep = np.float32(1.0 - self.damping)
        a = np.float32(self.diffusion)
        norm = 1.0 / self.total_gain if self.range_mode == "scale" else 1.0
        dry = np.float32(norm)
        wet = np.float32(norm * self.wet)

        out = np.empty(frame.shape, dtype=np.float32)
        for channel, state in enumerate(self._state):
            # One contiguous float32 copy of the channel; it is added to every comb.
            x = self._x
            x[...] = frame[..., channel]

            # Parallel combs: read each delayed output, then write the new input
            # plus the (damped) feedback back into the same slot.
            acc.fill(0.0)
            for delay, gain, buffer, store in state["combs"]:
                slot = buffer[n % delay]
                acc += slot
                if store is None:
                    slot *= gain
                else:
                    store *= damp
                    np.multiply(slot, keep, out=tmp)
                    store += tmp
                    np.multiply(store, gain, out=slot)
                slot += x
            acc *= state["norm"]

            # Allpass chain: v = in + a * v_delayed; out = v_delayed - a * v.
            for delay, buffer in state["allpasses"]:
                slot = buffer[n % delay]
                np.multiply(slot, a, out=tmp)
                tmp += acc
                np.multiply(tmp, -a, out=acc)
                acc += slot
                slot[:] = tmp

            x *= dry
            acc *= wet
            acc += x
            out[..., channel] = acc

        if self.range_mode == "clip":
            np.clip(out, 0.0, 255.0, out=out)
        self._n += 1
        return out
