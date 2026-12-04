"""Command line front end: parses arguments and calls the core pipeline.

    pixecho [echo] INPUT OUTPUT [options]
    pixecho reverb INPUT OUTPUT [options]

The effect name comes first; without one, the echo is used.
"""

from __future__ import annotations

import argparse
import sys

from pixecho import __version__
from pixecho.core.effects import echo as echo_module
from pixecho.core.effects import reverb as reverb_module
from pixecho.core.effects.base import Effect
from pixecho.core.effects.echo import EchoEffect
from pixecho.core.effects.reverb import ReverbEffect
from pixecho.core.errors import PixechoError
from pixecho.core.pipeline import DEFAULT_MEMORY_LIMIT_MB, process_video
from pixecho.core.timespec import parse_delay

DEFAULT_EFFECT = "echo"

_RANGE_HELP = "values above 255: scale = keep overall brightness, clip = cut off"
_PREFILL_HELP = (
    "history before the first frame: first = the first frame held forever "
    "(no fade-in), zero = black"
)


def _time(text: str):
    try:
        return parse_delay(text)
    except PixechoError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


# -- per-effect options ------------------------------------------------------


def _echo_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("echo")
    group.add_argument("--delay", type=_time, default="0.3s", metavar="TIME",
                       help="echo delay: seconds ('0.5s') or frames ('12f')")
    group.add_argument("--decay", type=float, default=0.6, metavar="K",
                       help="attenuation of each repeat, 0 < K < 1")
    group.add_argument("--mode", choices=echo_module.MODES, default="feedforward",
                       help="feedforward: a fixed number of repeats; "
                            "feedback: infinite decaying echo")
    group.add_argument("--repeats", type=int, default=4, metavar="N",
                       help="number of repeats (feedforward mode only)")
    group.add_argument("--mix", type=float, default=1.0, metavar="M",
                       help="dry/wet balance: 0 = original, 1 = full echo")
    group.add_argument("--range", dest="range_mode", choices=echo_module.RANGE_MODES,
                       default="scale", help=_RANGE_HELP)
    group.add_argument("--delay-r", type=_time, default=None, metavar="TIME",
                       help="delay of the red channel (default: --delay)")
    group.add_argument("--delay-g", type=_time, default=None, metavar="TIME",
                       help="delay of the green channel (default: --delay)")
    group.add_argument("--delay-b", type=_time, default=None, metavar="TIME",
                       help="delay of the blue channel (default: --delay)")
    group.add_argument("--prefill", choices=echo_module.PREFILL_MODES, default="first",
                       help=_PREFILL_HELP)


def _echo_build(args: argparse.Namespace) -> Effect:
    return EchoEffect(
        delay=args.delay, decay=args.decay, mode=args.mode, repeats=args.repeats,
        mix=args.mix, range_mode=args.range_mode, delay_r=args.delay_r,
        delay_g=args.delay_g, delay_b=args.delay_b, prefill=args.prefill,
    )


def _reverb_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("reverb")
    group.add_argument("--decay-time", type=_time, default="1.5s", metavar="TIME",
                       help="how long the tail takes to fade out (to 1/1000): "
                            "seconds ('1.5s') or frames ('45f')")
    group.add_argument("--size", type=_time, default="0.25s", metavar="TIME",
                       help="room size = the longest internal delay; larger gives "
                            "sparser, more separated repeats")
    group.add_argument("--damping", type=float, default=0.3, metavar="D",
                       help="0 to <1: how much each repeat is blurred in time; 0 = sharp")
    group.add_argument("--diffusion", type=float, default=0.0, metavar="A",
                       help="0 to <1: allpass gain; higher gives a more even trail "
                            "that detaches from the object; 0 = off")
    group.add_argument("--wet", type=float, default=1.0, metavar="W",
                       help="level of the tail relative to the original: 0 = off, "
                            "1 = equal, higher = brighter trails")
    group.add_argument("--range", dest="range_mode", choices=reverb_module.RANGE_MODES,
                       default="scale", help=_RANGE_HELP)
    group.add_argument("--spread", type=int, default=0, metavar="FRAMES",
                       help="extra frames of size for green (1x) and blue (2x): "
                            "colour fringes")
    group.add_argument("--prefill", choices=reverb_module.PREFILL_MODES, default="first",
                       help=_PREFILL_HELP)


def _reverb_build(args: argparse.Namespace) -> Effect:
    return ReverbEffect(
        decay_time=args.decay_time, size=args.size, damping=args.damping,
        diffusion=args.diffusion, wet=args.wet, range_mode=args.range_mode,
        spread=args.spread, prefill=args.prefill,
    )


#: name -> (one-line description, add arguments, build the effect from arguments)
COMMANDS = {
    "echo": ("Echo: distinct, fading copies of everything that moves.",
             _echo_arguments, _echo_build),
    "reverb": ("Reverb: a dense, smoothly fading trail.",
               _reverb_arguments, _reverb_build),
}


# -- parser ------------------------------------------------------------------


def build_parser(effect: str = DEFAULT_EFFECT) -> argparse.ArgumentParser:
    description, add_arguments, _ = COMMANDS[effect]
    others = ", ".join(name for name in COMMANDS if name != effect)
    prefix = "[echo]" if effect == DEFAULT_EFFECT else effect
    parser = argparse.ArgumentParser(
        prog="pixecho",
        usage=f"pixecho {prefix} INPUT OUTPUT [options]",
        description=f"{description} Every pixel is treated as a signal over time.",
        epilog=f"Other effects: {others}. See 'pixecho EFFECT --help'.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("input", metavar="INPUT", help="input video file")
    parser.add_argument("output", metavar="OUTPUT", help="output video file (H.264, e.g. out.mp4)")
    add_arguments(parser)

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
    argv = list(sys.argv[1:] if argv is None else argv)
    name = DEFAULT_EFFECT
    if argv and argv[0] in COMMANDS:
        name = argv.pop(0)
    args = build_parser(name).parse_args(argv)
    bar = None
    effect: Effect | None = None

    def on_start(info, buffer_bytes):
        nonlocal bar
        if args.quiet:
            return
        print(
            f"{info.width}x{info.height} @ {info.fps_float:.3f} fps | "
            f"{effect.describe()} | history buffer ~{buffer_bytes / 1024**2:.0f} MB",
            file=sys.stderr,
        )
        from tqdm import tqdm

        bar = tqdm(total=info.frame_count, unit="frame", dynamic_ncols=True)

    def progress(done, total):
        if bar is not None:
            bar.update(1)

    try:
        effect = COMMANDS[name][2](args)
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
