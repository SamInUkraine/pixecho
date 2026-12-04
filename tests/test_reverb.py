"""The reverb, checked against a direct evaluation of its formulas."""

from fractions import Fraction

import numpy as np
import pytest

from pixecho.core.effects import EFFECTS, Effect, ReverbEffect
from pixecho.core.effects.reverb import comb_gain, spaced_delays
from pixecho.core.errors import PixechoError
from pixecho.core.video_io import VideoInfo

H, W = 2, 3


def run(effect, frames):
    return np.stack([effect.process(frame) for frame in frames])


def impulse(length, at, value=255):
    frames = np.zeros((length, H, W, 3), dtype=np.uint8)
    frames[at] = value
    return frames


def reference_tail(x, plan, damping, diffusion):
    """Slow scalar version of the comb + allpass network (zero history), one channel."""
    x = np.asarray(x, dtype=np.float64)
    length = len(x)
    total = np.zeros(length)
    for delay, gain in zip(plan["comb_delays"], plan["comb_gains"]):
        written = np.zeros(length)  # b[n]
        store = 0.0
        for n in range(length):
            delayed = written[n - delay] if n >= delay else 0.0
            store = (1 - damping) * delayed + damping * store
            written[n] = x[n] + gain * store
            total[n] += delayed
    signal = total / sum(1 / (1 - g) for g in plan["comb_gains"])
    for delay in plan["allpass_delays"]:
        v = np.zeros(length)
        out = np.zeros(length)
        for n in range(length):
            delayed = v[n - delay] if n >= delay else 0.0
            v[n] = signal[n] + diffusion * delayed
            out[n] = delayed - diffusion * v[n]
        signal = out
    return signal


# -- structure ---------------------------------------------------------------


def test_delays_are_distinct_and_scale_with_size():
    assert spaced_delays(7, (0.43, 0.57, 0.77, 1.0)) == (3, 4, 5, 7)
    assert spaced_delays(30, (0.43, 0.57, 0.77, 1.0)) == (13, 17, 23, 30)
    # Too small to tell apart: forced to stay distinct.
    assert spaced_delays(1, (0.43, 0.57, 0.77, 1.0)) == (1, 2, 3, 4)


def test_comb_gain_gives_60_db_after_the_decay_time():
    delay, decay = 5, 40
    gain = comb_gain(delay, decay)
    # After decay/delay trips round the loop the level is 1/1000.
    assert gain ** (decay / delay) == pytest.approx(1e-3)


def test_layout_and_spread():
    effect = ReverbEffect(45, 7, diffusion=0.5, spread=2)
    layout = effect.layout()
    assert [channel["comb_delays"][-1] for channel in layout] == [7, 9, 11]
    assert layout[0]["allpass_delays"] == (1, 2)
    assert ReverbEffect(45, 7).layout()[0]["allpass_delays"] == ()


def test_seconds_are_resolved_in_setup():
    effect = ReverbEffect("1.5s", "0.25s")
    with pytest.raises(PixechoError):
        effect.layout()
    effect.setup(VideoInfo(W, H, Fraction(24), 100, False))
    assert effect.layout()[0]["comb_delays"][-1] == 6
    assert "decay 36f" in effect.describe()


# -- the formulas ------------------------------------------------------------


@pytest.mark.parametrize("damping, diffusion", [(0.0, 0.0), (0.4, 0.0), (0.0, 0.6), (0.3, 0.5)])
@pytest.mark.parametrize("dtype", [np.uint8, np.float32])
def test_matches_reference_on_random_signal(damping, diffusion, dtype):
    rng = np.random.default_rng(0)
    frames = rng.integers(0, 256, (80, H, W, 3)).astype(dtype)
    wet = 2.5
    effect = ReverbEffect(
        30, 7, damping=damping, diffusion=diffusion, wet=wet, spread=1, prefill="zero"
    )
    out = run(effect, frames)
    for channel, plan in enumerate(effect.layout()):
        x = frames[:, 1, 2, channel].astype(np.float64)
        expected = (x + wet * reference_tail(x, plan, damping, diffusion)) / (1 + wet)
        np.testing.assert_allclose(out[:, 1, 2, channel], expected, rtol=1e-3, atol=2e-2)
    assert out.dtype == np.float32


def test_impulse_gives_a_copy_at_every_comb_delay():
    effect = ReverbEffect(40, 7, damping=0, range_mode="clip", prefill="zero")
    plan = effect.layout()[0]
    norm = sum(1 / (1 - g) for g in plan["comb_gains"])
    out = run(effect, impulse(30, 0))[:, 0, 0, 0]
    assert out[0] == 255  # the original; the tail starts after the first delay
    for delay, gain in zip(plan["comb_delays"], plan["comb_gains"]):
        assert out[delay] == pytest.approx(255 / norm, rel=1e-5)
    # Second trip round the shortest comb (3 frames): frame 6, level g.
    assert out[6] == pytest.approx(255 * plan["comb_gains"][0] / norm, rel=1e-5)
    assert out[1] == 0 and out[2] == 0


def test_tail_fades_by_60_db_after_the_decay_time():
    decay = 30
    effect = ReverbEffect(decay, 6, damping=0, range_mode="clip", prefill="zero")
    out = run(effect, impulse(4 * decay, 0))[:, 0, 0, 0]
    early = out[1 : decay // 3].max()
    late = out[decay : decay + 12].max()
    # Each comb is at 1/1000 one decay time after its own first repeat, so
    # measured from frame 0 the level is within a small factor of that.
    assert 5e-4 < late / early < 1e-2
    assert out[3 * decay :].max() < early * 1e-6


def test_longer_decay_time_gives_a_longer_tail():
    frames = impulse(60, 0)
    short = run(ReverbEffect(15, 6, prefill="zero"), frames)[30:, 0, 0, 0]
    long = run(ReverbEffect(90, 6, prefill="zero"), frames)[30:, 0, 0, 0]
    assert np.abs(long).sum() > 20 * np.abs(short).sum()


def test_damping_blurs_repeats_in_time():
    frames = impulse(40, 0)
    sharp = run(ReverbEffect(40, 7, damping=0, prefill="zero"), frames)
    soft = run(ReverbEffect(40, 7, damping=0.6, prefill="zero"), frames)
    # Comb delays are 3, 4, 5 and 7, so no repeat of the undamped tail lands on
    # frame 11; damping smears the neighbouring repeats into it.
    assert sharp[11, 0, 0, 0] == 0
    assert soft[11, 0, 0, 0] > 0


def test_wet_zero_returns_the_input():
    rng = np.random.default_rng(1)
    frames = rng.integers(0, 256, (12, H, W, 3), dtype=np.uint8)
    for range_mode in ("scale", "clip"):
        out = run(ReverbEffect(20, 5, wet=0.0, range_mode=range_mode), frames)
        np.testing.assert_allclose(out, frames, atol=1e-4)


# -- range handling and initial history --------------------------------------


@pytest.mark.parametrize("settings", [{}, {"damping": 0}, {"diffusion": 0.6}, {"spread": 3}])
def test_scale_leaves_a_still_image_untouched(settings):
    rng = np.random.default_rng(2)
    still = np.repeat(rng.integers(0, 256, (1, H, W, 3), dtype=np.uint8), 40, axis=0)
    out = run(ReverbEffect(30, 7, wet=4.0, range_mode="scale", **settings), still)
    # Unit gain for a constant signal, and no fade-in thanks to prefill="first".
    np.testing.assert_allclose(out, still, rtol=2e-4, atol=2e-2)


def test_prefill_zero_fades_in_then_settles():
    still = np.full((300, H, W, 3), 200, dtype=np.uint8)
    out = run(ReverbEffect(30, 7, wet=1.0, prefill="zero"), still)
    np.testing.assert_allclose(out[0], 100.0, rtol=1e-5)  # dry half only
    np.testing.assert_allclose(out[-1], 200.0, rtol=1e-3)


def test_scale_stays_in_range_on_moving_content():
    rng = np.random.default_rng(3)
    frames = rng.integers(0, 2, (120, H, W, 3)).astype(np.uint8) * 255
    out = run(ReverbEffect(30, 7, wet=1.5, range_mode="scale"), frames)
    # Without the allpass every weight is positive, so 0..255 is guaranteed.
    assert out.min() >= -1e-3 and out.max() <= 255 + 1e-2


def test_clip_keeps_the_original_and_adds_the_tail():
    grey = np.full((300, H, W, 3), 40, dtype=np.uint8)
    out = run(ReverbEffect(30, 7, wet=0.5, range_mode="clip", prefill="zero"), grey)
    np.testing.assert_allclose(out[0], 40.0)  # original at full level
    np.testing.assert_allclose(out[-1], 60.0, rtol=1e-3)  # x + wet * tail

    white = np.full((60, H, W, 3), 255, dtype=np.uint8)
    out = run(ReverbEffect(30, 7, wet=0.5, range_mode="clip"), white)
    assert out.max() == 255.0 and out.min() == 255.0  # cut at 255


def test_output_stays_bounded_over_a_long_run():
    rng = np.random.default_rng(4)
    effect = ReverbEffect(200, 9, damping=0.5, diffusion=0.7, wet=3.0)
    peak = 0.0
    for _ in range(1500):
        frame = rng.integers(0, 256, (H, W, 3), dtype=np.uint8)
        peak = max(peak, float(np.abs(effect.process(frame)).max()))
    assert peak < 400


# -- plumbing ----------------------------------------------------------------


def test_reset_clears_history():
    effect = ReverbEffect(30, 7, prefill="zero")
    run(effect, impulse(5, 0))
    effect.reset()
    assert not run(effect, np.zeros((20, H, W, 3), dtype=np.uint8)).any()


def test_memory_estimate():
    info = VideoInfo(1920, 1080, Fraction(30), None, False)
    pixels = 1920 * 1080
    # size 7 -> combs 3+4+5+7 = 19, allpasses 1+2 = 3, damping state 4 -> 26 per channel
    assert ReverbEffect(45, 7, diffusion=0.5).memory_bytes(info) == 26 * 3 * pixels * 4
    assert ReverbEffect(45, 7, damping=0).memory_bytes(info) == 19 * 3 * pixels * 4


@pytest.mark.parametrize(
    "kwargs",
    [
        {"damping": 1.0}, {"damping": -0.1}, {"diffusion": 1.0}, {"wet": -0.1}, {"wet": float("nan")},
        {"spread": -1}, {"spread": 1.5}, {"range_mode": "wrap"}, {"prefill": "last"},
        {"decay_time": 0}, {"size": "big"},
    ],
)
def test_invalid_parameters(kwargs):
    with pytest.raises(PixechoError):
        ReverbEffect(**{"decay_time": 30, "size": 7, **kwargs})


def test_registry_and_interface():
    assert EFFECTS["reverb"] is ReverbEffect
    assert issubclass(ReverbEffect, Effect)
