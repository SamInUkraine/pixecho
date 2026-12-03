"""Generate a short test clip: a white square moving over black, with a beep track.

Sharp, fast motion on a dark background is where echo trails are easiest to see.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from pixecho.core.errors import FFmpegError, PixechoError
from pixecho.core.video_io import find_tool


def make_test_video(
    path: str | Path,
    *,
    duration: float = 4.0,
    width: int = 640,
    height: int = 360,
    fps: int = 30,
    square: int = 60,
) -> Path:
    """Write the test clip to `path` and return it."""
    path = Path(path)
    motion = (
        "[0:v][1:v]overlay="
        "x='(W-w)/2+(W-w)/2*sin(2*PI*t/2)':"
        "y='(H-h)/2+(H-h)/2*cos(2*PI*t/3)'[v]"
    )
    command = [
        find_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
        "-f", "lavfi", "-i", f"color=c=black:s={width}x{height}:r={fps}:d={duration}",
        "-f", "lavfi", "-i", f"color=c=white:s={square}x{square}:r={fps}:d={duration}",
        "-f", "lavfi", "-i", f"sine=frequency=440:beep_factor=2:duration={duration}",
        "-filter_complex", motion,
        "-map", "[v]", "-map", "2:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-t", str(duration),
        str(path),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(f"ffmpeg could not create {path}:\n{result.stderr.strip()}")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pixecho-testvideo",
        description="Generate a short test video (moving square + tone) for trying pixecho.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("output", nargs="?", default="test_input.mp4", help="file to create")
    parser.add_argument("--duration", type=float, default=4.0, help="length in seconds")
    parser.add_argument("--size", default="640x360", help="frame size, WIDTHxHEIGHT")
    parser.add_argument("--fps", type=int, default=30, help="frame rate")
    args = parser.parse_args(argv)
    try:
        try:
            width, height = (int(part) for part in args.size.lower().split("x"))
        except ValueError:
            raise PixechoError(f"Invalid size {args.size!r}: use WIDTHxHEIGHT, e.g. 640x360.")
        path = make_test_video(
            args.output, duration=args.duration, width=width, height=height, fps=args.fps
        )
    except PixechoError as error:
        print(f"pixecho-testvideo: error: {error}", file=sys.stderr)
        return 1
    print(f"Created {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
