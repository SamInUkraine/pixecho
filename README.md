# pixecho

pixecho applies audio effects to video by treating pixels as sound. The first
effect is an **echo in the time domain**: the brightness of every pixel (each
of R, G and B separately) across frames is a one-dimensional signal, and that
signal is run through the same echo you would put on a guitar. Moving objects
leave ghostly trails behind them; with a different delay per colour channel the
trails split into colour fringes. The video is processed as a stream, so
long 1080p files work on a laptop with 8 GB of RAM, and the original audio
track is copied to the output untouched.

## Installation

pixecho needs Python 3.10+ and ffmpeg (Linux; developed for Linux Mint).

```bash
sudo apt install ffmpeg

git clone <this repository> pixecho
cd pixecho
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
```

For development, `pip install -e ".[dev]"` also installs pytest; run the tests
with `pytest`.

## Quick start

```bash
pixecho input.mp4 output.mp4 --delay 0.3s --decay 0.6
```

No video at hand? Generate a 4-second clip of a white square moving over black
(with a beep track) and process that:

```bash
pixecho-testvideo test_input.mp4
pixecho test_input.mp4 test_output.mp4 --delay 0.3s --decay 0.6
```

## Parameters

```
pixecho INPUT OUTPUT [options]
```

| Option | Default | Description |
| --- | --- | --- |
| `INPUT` | required | Input video, any format ffmpeg can read. |
| `OUTPUT` | required | Output video (H.264, `-preset veryfast`), e.g. `out.mp4`. |
| `--delay TIME` | `0.3s` | Echo delay *d*. Seconds (`0.5s`) or frames (`12f`); the suffix is required. Seconds are rounded to the nearest frame, minimum 1. |
| `--decay K` | `0.6` | Attenuation *k* of each repeat, 0 < K < 1. Higher means longer trails. |
| `--mode {feedforward,feedback}` | `feedforward` | `feedforward`: a fixed number of repeats. `feedback`: an infinite, decaying echo. |
| `--repeats N` | `4` | Number of repeats *N* (feedforward only). |
| `--mix M` | `1.0` | Dry/wet balance: 0 = original only, 1 = full echo. |
| `--range {scale,clip}` | `scale` | What to do when the sum exceeds 255. `scale` divides by the total gain so nothing burns out; `clip` keeps the raw sum and cuts it at 255. |
| `--delay-r TIME` | `--delay` | Delay of the red channel. |
| `--delay-g TIME` | `--delay` | Delay of the green channel. |
| `--delay-b TIME` | `--delay` | Delay of the blue channel. |
| `--prefill {first,zero}` | `first` | What the signal is assumed to be before the video starts. `first`: the first frame held forever, so the video does not fade in. `zero`: black, the textbook initial condition. |
| `--crf N` | `18` | H.264 quality, 0-51; lower is better and larger. |
| `-y`, `--overwrite` | off | Replace the output file if it exists. |
| `--max-memory MB` | `3000` | Refuse to start if the frame history would need more than this. |
| `-q`, `--quiet` | off | No progress bar or summary. |
| `--version` | | Print the version. |

`scale` versus `clip` in practice: with `scale`, still areas keep exactly their
original brightness, while a moving object and its trail share that brightness
between them, so the object itself gets dimmer. With `clip`, the object keeps
full brightness and trails are added on top, at the cost of blown-out
highlights wherever bright trails overlap.

## Recipes

**Light trails.** A short, subtle smear behind motion; the picture stays close
to the original.

```bash
pixecho in.mp4 out.mp4 --delay 2f --decay 0.5 --repeats 3 --mix 0.6
```

**Distinct ghosts.** Four clearly separated, fading copies of everything that
moves, at full brightness.

```bash
pixecho in.mp4 out.mp4 --delay 0.25s --decay 0.6 --repeats 4 --range clip
```

**Infinite echo.** Feedback mode: every movement keeps repeating and fades out
slowly, like a long reverb tail. Raise `--decay` towards 0.9 for a longer tail.

```bash
pixecho in.mp4 out.mp4 --mode feedback --delay 0.2s --decay 0.8
```

**RGB fringes.** A different delay per channel: each trail separates into red,
green and blue copies that recombine to the original colour where nothing moves.

```bash
pixecho in.mp4 out.mp4 --delay-r 3f --delay-g 6f --delay-b 9f --decay 0.7 --range clip
```

## How it works

### Time mode: a pixel is a signal

Pick one pixel and one colour channel, say the red value at position (100, 50).
Write down that value for every frame and you get a sequence of numbers
`x[0], x[1], x[2], ...` where the index `n` is the frame number. That is
exactly what a digital audio signal is, with the frame number as time. A 1080p
video is 1920 x 1080 x 3 such signals, about 6.2 million, running in parallel.
pixecho applies the same echo to every one of them independently.

### The formulas

Feedforward echo, a fixed number `N` of repeats:

```
y[n] = x[n] + k^1 * x[n - d] + k^2 * x[n - 2d] + ... + k^N * x[n - N*d]
```

Feedback echo, repeating forever while fading:

```
y[n] = x[n] + k * y[n - d]
```

Dry/wet mix:

```
out[n] = (1 - mix) * x[n] + mix * y[n]
```

Here `d` is the delay in frames and `k` is the decay (0 < k < 1).

The largest possible gain of `y` over `x` (reached on a pixel that never
changes) is

```
G = 1 + k + k^2 + ... + k^N          (feedforward)
```

```
G = 1 / (1 - k)                      (feedback)
```

and with `--range scale` the result is divided by the gain of the whole mix:

```
out_scaled[n] = out[n] / ((1 - mix) + mix * G)
```

### A worked example

Take `d = 3`, `k = 0.5`, `N = 3`, and a pixel that is black except for a single
white flash (255) in frame 2.

| Frame | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| input `x` | 0 | 0 | **255** | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| feedforward `y` | 0 | 0 | **255** | 0 | 0 | **127.5** | 0 | 0 | **63.8** | 0 | 0 | **31.9** | 0 | 0 | 0 |
| feedback `y` | 0 | 0 | **255** | 0 | 0 | **127.5** | 0 | 0 | **63.8** | 0 | 0 | **31.9** | 0 | 0 | **15.9** |

The flash comes back every 3 frames at 1/2, 1/4 and 1/8 of its brightness
(`k`, `k^2`, `k^3`). Feedforward stops after `N = 3` copies; feedback carries on
with 1/16, 1/32 and so on. Now imagine the flash is a bright object passing
over that pixel: each pixel along its path replays the object a little later,
and together those replays form the trail.

With `--range scale` every value in the feedforward row is divided by
`G = 1 + 0.5 + 0.25 + 0.125 = 1.875`, giving 136, 68, 34 and 17.

### Why streaming, and how much memory it needs

Both formulas only look backwards: frame `n` needs earlier inputs or earlier
outputs, never later ones. So pixecho never loads the video. ffmpeg decodes
one frame at a time into a pipe, the effect updates a ring buffer holding just
the history it needs, and the result goes straight into a second ffmpeg that
encodes it and copies the audio.

What is kept in memory, per colour channel:

```
feedforward: the last N * d input frames,  1 byte per pixel   (uint8)
```

```
feedback:    the last d output frames,     4 bytes per pixel  (float32)
```

Feedback has to store its own unrounded output, hence float32; feedforward
stores the decoder's 8-bit frames as they are and converts on the fly.
The arithmetic itself is always float32.

For 1080p (about 2.07 million pixels per channel) at 30 fps:

| Settings | History kept | Memory |
| --- | --- | --- |
| feedforward, `--delay 0.3s --repeats 4` (defaults) | 36 frames | about 215 MB |
| feedforward, `--delay 0.5s --repeats 6` | 90 frames | about 535 MB |
| feedback, `--delay 0.5s` | 15 frames | about 355 MB |
| feedback, `--delay 2s` | 60 frames | about 1.4 GB |

Memory does not depend on the length of the video. pixecho prints the estimate
before it starts and refuses to run if it is above `--max-memory`, rather than
letting the machine start swapping.

## Project structure

```
pixecho/
  cli.py               argument parsing and progress bar; calls the pipeline
  testvideo.py         pixecho-testvideo: generates the demo clip
  core/                no dependency on the CLI; a GUI can call it directly
    pipeline.py        process_video(): reader -> effects -> writer
    video_io.py        ffprobe, FrameReader, FrameWriter (ffmpeg pipes)
    timespec.py        "0.5s" / "12f" parsing
    errors.py          PixechoError and friends
    effects/
      base.py          Effect base class and the frame contract
      echo.py          EchoEffect
tests/                 pytest suite
```

Using the core from other code, for example a GUI:

```python
from pixecho.core import process_video
from pixecho.core.effects import EchoEffect

effect = EchoEffect(delay="0.3s", decay=0.6, mode="feedback")
process_video("in.mp4", "out.mp4", effect,
              progress=lambda done, total: print(done, total))
```

### Adding a new effect

1. Create `pixecho/core/effects/myeffect.py` with a subclass of `Effect`:

   ```python
   import numpy as np
   from pixecho.core.effects.base import Effect

   class Distortion(Effect):
       name = "distortion"

       def __init__(self, drive: float = 4.0):
           self.drive = np.float32(drive)

       def process(self, frame: np.ndarray) -> np.ndarray:
           x = frame.astype(np.float32) / 127.5 - 1.0      # to -1..1
           return (np.tanh(x * self.drive) + 1.0) * 127.5  # back to 0..255
   ```

   `process()` receives frames one by one, in order, as `(height, width, 3)`
   RGB arrays on a 0..255 scale (uint8 from the decoder, float32 from a
   previous effect) and returns a float32 array on the same scale. Keep any
   history as instance state. Optionally override `setup(info)` (frame rate and
   size, called before the first frame), `reset()` and `memory_bytes(info)`.

2. Register it in `pixecho/core/effects/__init__.py` by adding it to `EFFECTS`.

3. Expose its parameters in `cli.py`. `process_video()` accepts a single effect
   or a list, so effects can be chained: `process_video(src, dst, [echo, distortion])`.

A new *mode* (for example treating each row of a frame as the signal instead of
each pixel over time) is also just an `Effect`: the mode is the choice of axis
that `process()` works along, so nothing in the pipeline has to change.
