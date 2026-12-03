"""The echo formulas, checked on small synthetic frame sequences."""

from fractions import Fraction

import numpy as np
import pytest

from pixecho.core.effects import EFFECTS, EchoEffect, Effect, to_uint8
from pixecho.core.errors import PixechoError
from pixecho.core.video_io import VideoInfo

H, W = 2, 3


def run(effect, frames):
    """Feed frames through the effect; result has shape (n, H, W, 3)."""
    return np.stack([effect.process(frame) for frame in frames])


def impulse(length, at, value=255, dtype=np.uint8):
    """Black frames with a single uniformly bright frame at index `at`."""
    frames = np.zeros((length, H, W, 3), dtype=dtype)
    frames[at] = value
    return frames


def reference(x, mode, d, k, repeats, mix):
    """Direct, slow evaluation of the formulas for one channel (zero history)."""
    x = x.astype(np.float64)
    y = np.zeros_like(x)
    for n in range(len(x)):
        y[n] = x[n]
        if mode == "feedback":
            if n - d >= 0:
                y[n] += k * y[n - d]
        else:
            for i in range(1, repeats + 1):
                if n - i * d >= 0:
                    y[n] += k**i * x[n - i * d]
    return (1 - mix) * x + mix * y


# -- impulse responses -------------------------------------------------------


def test_feedforward_impulse_gives_n_decaying_copies():
    d, k, repeats, start = 3, 0.5, 3, 2
    effect = EchoEffect(d, k, mode="feedforward", repeats=repeats, range_mode="clip")
    out = run(effect, impulse(20, start))

    expected = np.zeros(20)
    expected[start] = 255
    expected[start + d] = 255 * k
    expected[start + 2 * d] = 255 * k**2
    expected[start + 3 * d] = 255 * k**3
    # Exactly N copies at d, 2d, 3d; black everywhere else, including at 4d.
    for channel in range(3):
        np.testing.assert_allclose(out[:, 0, 0, channel], expected, rtol=1e-6)
    assert out.dtype == np.float32
    assert (out == out[:, :1, :1, :]).all(), "every pixel must behave the same"


def test_feedback_impulse_decays_forever():
    d, k, start = 4, 0.6, 1
    effect = EchoEffect(d, k, mode="feedback", range_mode="clip")
    out = run(effect, impulse(50, start))[:, 0, 0, 0]

    expected = np.zeros(50)
    for i in range((50 - start - 1) // d + 1):
        expected[start + i * d] = 255 * k**i
    np.testing.assert_allclose(out, expected, rtol=1e-5)
    assert out[start + 10 * d] > 0  # still echoing long after N would have ended


def test_per_channel_delays():
    k = 0.5
    effect = EchoEffect(
        5, k, repeats=1, range_mode="clip", delay_r=2, delay_b="7f", prefill="zero"
    )
    assert effect.frame_delays == (2, 5, 7)
    out = run(effect, impulse(12, 0))[:, 0, 0, :]
    for channel, d in enumerate((2, 5, 7)):
        expected = np.zeros(12)
        expected[0], expected[d] = 255, 255 * k
        np.testing.assert_allclose(out[:, channel], expected, rtol=1e-6)


def test_mix_blends_dry_and_wet():
    d, k, mix = 2, 0.5, 0.25
    effect = EchoEffect(d, k, repeats=2, mix=mix, range_mode="clip", prefill="zero")
    out = run(effect, impulse(8, 0, value=200))[:, 0, 0, 0]
    # out = (1 - mix) * x + mix * y: the dry frame is untouched, echoes are scaled.
    np.testing.assert_allclose(out[[0, 2, 4, 6]], [200, mix * 100, mix * 50, 0], rtol=1e-6)


def test_mix_zero_returns_the_input():
    rng = np.random.default_rng(1)
    frames = rng.integers(0, 256, (10, H, W, 3), dtype=np.uint8)
    for mode in ("feedforward", "feedback"):
        out = run(EchoEffect(3, 0.7, mode=mode, mix=0.0, range_mode="scale"), frames)
        np.testing.assert_allclose(out, frames, atol=1e-4)


# -- against the formulas on random data -------------------------------------


@pytest.mark.parametrize("mode", ["feedforward", "feedback"])
@pytest.mark.parametrize("dtype", [np.uint8, np.float32])
def test_matches_reference_on_random_signal(mode, dtype):
    rng = np.random.default_rng(0)
    frames = rng.integers(0, 256, (40, H, W, 3)).astype(dtype)
    delays, k, repeats, mix = (2, 3, 5), 0.6, 3, 0.8
    effect = EchoEffect(
        delays[1], k, mode=mode, repeats=repeats, mix=mix, range_mode="scale",
        delay_r=delays[0], delay_b=delays[2], prefill="zero",
    )
    out = run(effect, frames)
    for channel, d in enumerate(delays):
        expected = reference(frames[..., channel], mode, d, k, repeats, mix) / effect.total_gain
        np.testing.assert_allclose(out[..., channel], expected, rtol=1e-4, atol=1e-3)


# -- range handling ----------------------------------------------------------


def test_gain_values():
    assert EchoEffect(1, 0.5, mode="feedforward", repeats=3).gain == pytest.approx(1.875)
    assert EchoEffect(1, 0.5, mode="feedback").gain == pytest.approx(2.0)
    # total = (1 - mix) + mix * gain
    assert EchoEffect(1, 0.5, mode="feedback", mix=0.5).total_gain == pytest.approx(1.5)


def test_scale_divides_impulse_by_total_gain():
    d, k, repeats = 2, 0.5, 3
    effect = EchoEffect(d, k, repeats=repeats, range_mode="scale", prefill="zero")
    gain = 1 + k + k**2 + k**3
    out = run(effect, impulse(10, 0))[:, 0, 0, 0]
    np.testing.assert_allclose(
        out[[0, 2, 4, 6, 8]], np.array([255, 255 * k, 255 * k**2, 255 * k**3, 0]) / gain,
        rtol=1e-6,
    )


@pytest.mark.parametrize("mode", ["feedforward", "feedback"])
@pytest.mark.parametrize("prefill", ["first", "zero"])
def test_scale_never_exceeds_255(mode, prefill):
    white = np.full((200, H, W, 3), 255, dtype=np.uint8)
    effect = EchoEffect(2, 0.8, mode=mode, repeats=5, range_mode="scale", prefill=prefill)
    out = run(effect, white)
    assert out.max() <= 255.0 + 1e-3
    # A constant signal converges to exactly its own brightness.
    np.testing.assert_allclose(out[-1], 255.0, rtol=1e-4)


@pytest.mark.parametrize("mode", ["feedforward", "feedback"])
def test_clip_overflows_are_cut_at_255(mode):
    white = np.full((30, H, W, 3), 255, dtype=np.uint8)
    out = run(EchoEffect(2, 0.8, mode=mode, repeats=5, range_mode="clip", prefill="zero"), white)
    np.testing.assert_allclose(out[0], 255.0)  # nothing to add yet
    assert out.max() == 255.0  # the raw sum would be far above 255
    np.testing.assert_allclose(out[-1], 255.0)


def test_clip_keeps_dim_values_untouched():
    grey = np.full((20, H, W, 3), 40, dtype=np.uint8)
    out = run(EchoEffect(2, 0.5, repeats=2, range_mode="clip", prefill="zero"), grey)
    np.testing.assert_allclose(out[-1], 40 * 1.75, rtol=1e-6)  # 70: brighter, not clipped


# -- initial history ---------------------------------------------------------


@pytest.mark.parametrize("mode", ["feedforward", "feedback"])
def test_prefill_first_has_no_fade_in(mode):
    rng = np.random.default_rng(2)
    still = np.repeat(rng.integers(0, 256, (1, H, W, 3), dtype=np.uint8), 12, axis=0)
    out = run(EchoEffect(3, 0.7, mode=mode, range_mode="scale", prefill="first"), still)
    # A still image stays exactly as it was, from the very first frame.
    np.testing.assert_allclose(out, still, rtol=1e-4, atol=1e-3)


def test_prefill_zero_fades_in():
    still = np.full((12, H, W, 3), 200, dtype=np.uint8)
    out = run(EchoEffect(3, 0.5, repeats=1, range_mode="scale", prefill="zero"), still)
    np.testing.assert_allclose(out[0], 200 / 1.5, rtol=1e-6)
    np.testing.assert_allclose(out[-1], 200, rtol=1e-6)


# -- plumbing ----------------------------------------------------------------


def test_seconds_are_resolved_in_setup():
    effect = EchoEffect("0.5s", 0.5, delay_g="12f")
    with pytest.raises(PixechoError):
        effect.frame_delays
    effect.setup(VideoInfo(W, H, Fraction(30), 100, False))
    assert effect.frame_delays == (15, 12, 15)


def test_reset_clears_history():
    effect = EchoEffect(2, 0.5, range_mode="clip", prefill="zero")
    run(effect, impulse(3, 0))
    effect.reset()
    out = run(effect, np.zeros((4, H, W, 3), dtype=np.uint8))
    assert not out.any()


def test_memory_estimate():
    info = VideoInfo(1920, 1080, Fraction(30), None, False)
    pixels = 1920 * 1080
    # feedforward: N * d input frames per channel, 1 byte per sample
    assert EchoEffect(10, 0.5, repeats=4).memory_bytes(info) == 4 * 10 * 3 * pixels
    # feedback: d output frames per channel, float32
    assert EchoEffect(10, 0.5, mode="feedback").memory_bytes(info) == 10 * 3 * pixels * 4
    # feedforward history keeps the decoder's uint8 frames as they are
    effect = EchoEffect(10, 0.5, repeats=4)
    effect.process(np.zeros((H, W, 3), dtype=np.uint8))
    assert all(buffer.dtype == np.uint8 for buffer in effect._buffers)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"decay": 0.0}, {"decay": 1.0}, {"decay": 1.5}, {"mix": -0.1}, {"mix": 1.1},
        {"repeats": 0}, {"mode": "sideways"}, {"range_mode": "wrap"}, {"delay": 0},
        {"delay": "soon"}, {"prefill": "last"},
    ],
)
def test_invalid_parameters(kwargs):
    params = {"delay": 3, "decay": 0.5, **kwargs}
    with pytest.raises(PixechoError):
        EchoEffect(**params)


def test_registry_and_interface():
    assert EFFECTS["echo"] is EchoEffect
    assert issubclass(EchoEffect, Effect)


def test_to_uint8_rounds_and_clips():
    frame = np.array([[[-5.0, 0.4, 0.6], [127.5, 254.6, 300.0]]], dtype=np.float32)
    np.testing.assert_array_equal(to_uint8(frame), [[[0, 0, 1], [128, 255, 255]]])
