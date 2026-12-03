"""Command line front end: parses arguments and calls the core pipeline."""

from __future__ import annotations

import argparse
import sys

from pixecho import __version__
from pixecho.core.effects.echo import MODES, PREFILL_MODES, RANGE_MODES, EchoEffect
from pixecho.core.errors import PixechoError
from pixecho.core.pipeline import DEFAULT_MEMORY_LIMIT_MB, process_video
from pixecho.core.timespec import parse_delay


def _delay(text: str):
    try:
        return parse_delay(text)
    except PixechoError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pixecho",
        description="Apply an audio-style echo to video: every pixel is a signal over time.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("input", help="input video file")
    parser.add_argument("output", help="output video file (H.264, e.g. out.mp4)")

    echo = parser.add_argument_group("echo")
    echo.add_argument("--delay", type=_delay, default="0.3s", metavar="TIME",
                      help="echo delay: seconds ('0.5s') or frames ('12f')")
    echo.add_argument("--decay", type=float, default=0.6, metavar="K",
                      help="attenuation of each repeat, 0 < K < 1")
    echo.add_argument("--mode", choices=MODES, default="feedforward",
                      help="feedforward: a fixed number of repeats; feedback: infinite decaying echo")
    echo.add_argument("--repeats", type=int, default=4, metavar="N",
                      help="number of repeats (feedforward mode only)")
    echo.add_argument("--mix", type=float, default=1.0, metavar="M",
                      help="dry/wet balance: 0 = original, 1 = full echo")
    echo.add_argument("--range", dest="range_mode", choices=RANGE_MODES, default="scale",
                      help="values above 255: scale = divide by the total gain, clip = cut off")
    echo.add_argument("--delay-r", type=_delay, default=None, metavar="TIME",
                      help="delay of the red channel (default: --delay)")
    echo.add_argument("--delay-g", type=_delay, default=None, metavar="TIME",
                      help="delay of the green channel (default: --delay)")
    echo.add_argument("--delay-b", type=_delay, default=None, metavar="TIME",
                      help="delay of the blue channel (default: --delay)")
    echo.add_argument("--prefill", choices=PREFILL_MODES, default="first",
                      help="history before the first frame: first = the first frame held "
                           "forever (no fade-in), zero = black")

    out = parser.add_argument_group("output")
    out.add_argument("--crf", type=int, default=18,
                     help="H.264 quality, 0-51 (lower is better)")
    out.add_argument("-y", "--overwrite", action="store_true",
                     help="replace the output file if it exists")
    out.add_argument("--max-memory", type=float, default=DEFAULT_MEMORY_LIMIT_MB, metavar="MB",
                     help="refuse to start if the frame history would need more than this")
    out.add_argument("-q", "--quiet", action="store_true", help="no progress bar or summary")
    parser.add_argument("--version", action="version", version=f"pixecho {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    bar = None

    def on_start(info, buffer_bytes):
        nonlocal bar
        if args.quiet:
            return
        delays = "/".join(f"{d}f" for d in effect.frame_delays)
        print(
            f"{info.width}x{info.height} @ {info.fps_float:.3f} fps | "
            f"{effect.mode} echo, delay R/G/B = {delays}, "
            f"history buffer ~{buffer_bytes / 1024**2:.0f} MB",
            file=sys.stderr,
        )
        from tqdm import tqdm

        bar = tqdm(total=info.frame_count, unit="frame", dynamic_ncols=True)

    def progress(done, total):
        if bar is not None:
            bar.update(1)

    try:
        effect = EchoEffect(
            delay=args.delay,
            decay=args.decay,
            mode=args.mode,
            repeats=args.repeats,
            mix=args.mix,
            range_mode=args.range_mode,
            delay_r=args.delay_r,
            delay_g=args.delay_g,
            delay_b=args.delay_b,
            prefill=args.prefill,
        )
        result = process_video(
            args.input,
            args.output,
            effect,
            crf=args.crf,
            overwrite=args.overwrite,
            memory_limit_mb=args.max_memory,
            progress=progress,
            on_start=on_start,
        )
    except PixechoError as error:
        if bar is not None:
            bar.close()
        print(f"pixecho: error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        if bar is not None:
            bar.close()
        print("pixecho: interrupted, partial output removed", file=sys.stderr)
        return 130

    if bar is not None:
        bar.close()
    if not args.quiet:
        audio = "audio copied" if result.info.has_audio else "no audio track"
        print(f"Done: {result.frames} frames -> {args.output} ({audio})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
