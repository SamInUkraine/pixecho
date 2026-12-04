# pixecho

pixecho applies audio effects to video by treating pixels as sound. The
brightness of every pixel (each of R, G and B separately) across frames is a
one-dimensional signal, and that signal is run through the same effects you
would put on a guitar. There are two so far, both working in the time domain:
an **echo**, which leaves distinct, fading copies behind everything that moves,
and a **reverb**, which leaves a dense, smoothly fading trail. With different
settings per colour channel the trails split into colour fringes. The video is
processed as a stream, so long 1080p files work on a laptop with 8 GB of RAM,
and the original audio track is copied to the output untouched.

## Installation

pixecho needs Python 3.10+ and ffmpeg (Linux; developed for Linux Mint).

```bash
sudo apt install ffmpeg

git clone https://github.com/SamInUkraine/pixecho.git
cd pixecho
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
```

For development, `pip install -e ".[dev]"` also installs pytest; run the tests
with `pytest`.

## Quick start

```bash
pixecho input.mp4 output.mp4 --delay 0.3s --decay 0.6
pixecho reverb input.mp4 output.mp4 --decay-time 2s --range clip --wet 4
```

The first command is the echo (the default effect), the second the reverb.

No video at hand? Generate a 4-second clip of a white square moving over black
(with a beep track) and process that:

```bash
pixecho-testvideo test_input.mp4
pixecho test_input.mp4 test_echo.mp4 --delay 0.3s --decay 0.6
pixecho reverb test_input.mp4 test_reverb.mp4 --range clip --wet 4
```

## Parameters

```
pixecho [echo] INPUT OUTPUT [options]
pixecho reverb INPUT OUTPUT [options]
```

The effect name comes first. Without one, the echo is used. Times are given in
seconds (`0.5s`) or frames (`12f`); the suffix is required, and seconds are
rounded to the nearest frame (minimum 1). `pixecho --help` and
`pixecho reverb --help` print the same information.

### Common options

| Option | Default | Description |
| --- | --- | --- |
| `INPUT` | required | Input video, any format ffmpeg can read. |
| `OUTPUT` | required | Output video (H.264, `-preset veryfast`), e.g. `out.mp4`. |
| `--range {scale,clip}` | `scale` | What to do when the sum exceeds 255. `scale` divides by the total gain so nothing burns out; `clip` keeps the raw sum and cuts it at 255. |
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
highlights wherever bright trails overlap or the picture is bright and still.

### Echo options

| Option | Default | Description |
| --- | --- | --- |
| `--delay TIME` | `0.3s` | Echo delay *d*. |
| `--decay K` | `0.6` | Attenuation *k* of each repeat, 0 < K < 1. Higher means longer trails. |
| `--mode {feedforward,feedback}` | `feedforward` | `feedforward`: a fixed number of repeats. `feedback`: an infinite, decaying echo. |
| `--repeats N` | `4` | Number of repeats *N* (feedforward only). |
| `--mix M` | `1.0` | Dry/wet balance: 0 = original only, 1 = full echo. |
| `--delay-r TIME` | `--delay` | Delay of the red channel. |
| `--delay-g TIME` | `--delay` | Delay of the green channel. |
| `--delay-b TIME` | `--delay` | Delay of the blue channel. |

### Reverb options

| Option | Default | Description |
| --- | --- | --- |
| `--decay-time TIME` | `1.5s` | How long the trail takes to fade out (to 1/1000 of its level, the RT60 of audio reverbs). |
| `--size TIME` | `0.25s` | "Room size": the longest of the four internal delays; the others are 43%, 57% and 77% of it. Small sizes give a smooth smear, large sizes give separate repeats. |
| `--damping D` | `0.3` | 0 to <1. How much each repeat is blurred in time compared with the previous one. 0 keeps every repeat sharp. |
| `--diffusion A` | `0` | 0 to <1. Adds two allpass filters with this gain. The trail becomes more even and builds up later, so it detaches from the object. 0 switches them off. |
| `--wet W` | `1.0` | Level of the trail relative to the original. 0 = no effect, 1 = the trail carries as much light as the original, higher = brighter trail. |
| `--spread FRAMES` | `0` | Adds this many frames to the size for green and twice as many for blue, so the three colour trails drift apart. |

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

**Comet tail.** Reverb with the object at full brightness and a bright, smooth
trail that fades over two seconds.

```bash
pixecho reverb in.mp4 out.mp4 --decay-time 2s --range clip --wet 4
```

**Long exposure.** Reverb in `scale` mode: brightness is preserved, still areas
stay sharp and everything that moves dissolves into a soft smear.

```bash
pixecho reverb in.mp4 out.mp4 --decay-time 3s --size 0.15s --damping 0.5 --wet 3
```

**Rainbow reverb.** The red, green and blue trails use different delays and
drift apart into shifting colours.

```bash
pixecho reverb in.mp4 out.mp4 --decay-time 2.5s --spread 3 --range clip --wet 4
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

### Reverb

An echo repeats the signal at one regular interval. A reverb is what a room
does: many echoes with different intervals overlapping, so densely that they
merge into one fading tail. pixecho uses the classic Schroeder design. Four
feedback combs (each one is the infinite echo from above) with different
delays `d_1 .. d_4` run in parallel on the same input.

Each comb `i`, with damping:

```
c_i[n] = b_i[n - d_i]
```

```
s_i[n] = (1 - damp) * c_i[n] + damp * s_i[n - 1]
```

```
b_i[n] = x[n] + g_i * s_i[n]
```

`c_i` is the comb's delayed output, `s_i` a smoothed copy of it (the damping:
every trip round the loop blurs the repeat a little more) and `b_i` what is
written back into the delay line. The feedback gain follows from the decay
time `T` in frames, so that every comb fades by a factor of 1000 in that time:

```
g_i = 10 ^ (-3 * d_i / T)
```

The tail is the sum of the combs, normalised to a gain of exactly 1 for a
constant signal:

```
r[n] = (c_1[n] + c_2[n] + c_3[n] + c_4[n]) / (1/(1-g_1) + 1/(1-g_2) + 1/(1-g_3) + 1/(1-g_4))
```

With `--diffusion a` above 0, the tail additionally passes through two allpass
filters with delays `m_j`:

```
v[n] = in[n] + a * v[n - m_j]
```

```
out[n] = v[n - m_j] - a * v[n]
```

Finally the tail is added to the original:

```
y[n] = x[n] + wet * r[n]
```

`--range scale` divides `y` by its total gain `1 + wet`; `--range clip` cuts
it at 255.

For example, at 30 fps the defaults (`--size 0.25s`, `--decay-time 1.5s`) give
comb delays of 3, 5, 6 and 8 frames with gains 0.63, 0.46, 0.40 and 0.29. A
single flash in frame 0 comes back in frames 3, 5, 6 and 8, then again in 6
(3+3), 9, 10 (5+5), 12, 15, 16 and so on, each time weaker: within a second
almost every frame carries a faint copy, and by frame 45 they have all but
vanished. Because the delays differ, the copies of a moving object land at
irregular distances behind it and blend into a continuous trail instead of a
row of evenly spaced ghosts.

The allpass filters have a negative term (`- a * v[n]`), which removes light
right behind the object and returns it later. That is why higher diffusion
makes the trail more even but separates it from the object.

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

```
reverb:      the four comb delays (about 2.8 * size frames in total), plus 4
             frames for damping, plus the allpass delays, 4 bytes per pixel
```

Feedback and reverb have to store their own unrounded output, hence float32;
feedforward stores the decoder's 8-bit frames as they are and converts on the
fly. The arithmetic itself is always float32.

For 1080p (about 2.07 million pixels per channel) at 30 fps:

| Settings | History kept | Memory |
| --- | --- | --- |
| feedforward, `--delay 0.3s --repeats 4` (defaults) | 36 frames | about 215 MB |
| feedforward, `--delay 0.5s --repeats 6` | 90 frames | about 535 MB |
| feedback, `--delay 0.5s` | 15 frames | about 355 MB |
| feedback, `--delay 2s` | 60 frames | about 1.4 GB |
| reverb, defaults (`--size 0.25s`) | 26 frames | about 620 MB |
| reverb, `--size 0.5s` | 46 frames | about 1.1 GB |
| reverb, `--size 1s` | 87 frames | about 2.1 GB |

The reverb's memory depends on `--size` only, not on `--decay-time`: a longer
trail costs nothing extra.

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
      reverb.py        ReverbEffect
tests/                 pytest suite
```

Using the core from other code, for example a GUI:

```python
from pixecho.core import process_video
from pixecho.core.effects import EchoEffect, ReverbEffect

effect = EchoEffect(delay="0.3s", decay=0.6, mode="feedback")
# or: effect = ReverbEffect(decay_time="2s", range_mode="clip", wet=4)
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
   size, called before the first frame), `reset()`, `memory_bytes(info)` and
   `describe()`.

2. Register it in `pixecho/core/effects/__init__.py` by adding it to `EFFECTS`.

3. Expose it in `cli.py`: write one function that adds its options to the
   parser and one that builds the effect from the parsed arguments, and add
   both to `COMMANDS`. It is then available as `pixecho distortion IN OUT ...`.

`process_video()` accepts a single effect or a list, so effects can be chained
from code: `process_video(src, dst, [echo, reverb])`.

A new *mode* (for example treating each row of a frame as the signal instead of
each pixel over time) is also just an `Effect`: the mode is the choice of axis
that `process()` works along, so nothing in the pipeline has to change.
