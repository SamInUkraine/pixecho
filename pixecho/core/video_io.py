"""Reading and writing raw video frames through ffmpeg pipes.

Frames are numpy arrays of shape (height, width, 3), dtype uint8, RGB order.
Only one frame at a time passes through this module; nothing is buffered here.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Iterator

import numpy as np

from pixecho.core.errors import FFmpegError, FFmpegNotFoundError

_INSTALL_HINT = (
    "{tool} was not found. pixecho needs ffmpeg to read and write video.\n"
    "Install it with:  sudo apt install ffmpeg"
)


def find_tool(name: str) -> str:
    """Return the full path of ffmpeg/ffprobe or raise a readable error."""
    path = shutil.which(name)
    if path is None:
        raise FFmpegNotFoundError(_INSTALL_HINT.format(tool=name))
    return path


@dataclass(frozen=True)
class VideoInfo:
    """What the pipeline and the effects need to know about a video."""

    width: int
    height: int
    fps: Fraction
    frame_count: int | None  # estimate, used for the progress bar only
    has_audio: bool

    @property
    def fps_float(self) -> float:
        return float(self.fps)

    @property
    def frame_bytes(self) -> int:
        return self.width * self.height * 3


def _fraction(text: str | None) -> Fraction | None:
    try:
        value = Fraction(text) if text else None
    except (ValueError, ZeroDivisionError):
        return None
    return value if value and value > 0 else None


def _rotation(stream: dict) -> int:
    for side_data in stream.get("side_data_list", []):
        if "rotation" in side_data:
            return int(float(side_data["rotation"]))
    try:
        return int(float(stream.get("tags", {}).get("rotate", 0)))
    except ValueError:
        return 0


def probe(path: str | Path) -> VideoInfo:
    """Read size, frame rate, frame count and audio presence with ffprobe."""
    path = Path(path)
    if not path.is_file():
        raise FFmpegError(f"Input file not found: {path}")
    command = [
        find_tool("ffprobe"), "-v", "error", "-print_format", "json",
        "-show_streams", "-show_format", str(path),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(f"ffprobe could not read {path}:\n{result.stderr.strip()}")
    data = json.loads(result.stdout or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise FFmpegError(f"No video stream found in {path}")

    width, height = int(video["width"]), int(video["height"])
    # ffmpeg applies the rotation flag while decoding (phone videos), so the
    # frames we receive have swapped sides.
    if abs(_rotation(video)) % 180 == 90:
        width, height = height, width

    fps = _fraction(video.get("avg_frame_rate")) or _fraction(video.get("r_frame_rate"))
    if fps is None:
        raise FFmpegError(f"Could not determine the frame rate of {path}")

    frame_count: int | None = None
    if str(video.get("nb_frames", "")).isdigit():
        frame_count = int(video["nb_frames"])
    else:
        duration = video.get("duration") or data.get("format", {}).get("duration")
        try:
            frame_count = round(float(duration) * fps)
        except (TypeError, ValueError):
            frame_count = None

    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    return VideoInfo(width, height, fps, frame_count or None, has_audio)


def _stderr_tail(log, limit: int = 2000) -> str:
    try:
        log.seek(0)
        return log.read().decode("utf-8", errors="replace").strip()[-limit:]
    except (OSError, ValueError):
        return ""


class FrameReader:
    """Decode a video into RGB frames, one at a time.

    Use as a context manager and iterate over it. Output is forced to a constant
    frame rate (info.fps) so that frame numbers map evenly onto time.
    """

    def __init__(self, path: str | Path, info: VideoInfo | None = None):
        self.path = Path(path)
        self.info = info or probe(self.path)
        self._proc: subprocess.Popen | None = None
        self._log = None

    def __enter__(self) -> "FrameReader":
        command = [
            find_tool("ffmpeg"), "-v", "error", "-nostdin",
            "-i", str(self.path),
            "-map", "0:v:0", "-an", "-sn",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-r", str(self.info.fps),
            "-",
        ]
        self._log = tempfile.TemporaryFile()
        self._proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=self._log)
        return self

    def __iter__(self) -> Iterator[np.ndarray]:
        assert self._proc is not None, "FrameReader must be used as a context manager"
        info = self.info
        stream = self._proc.stdout
        while True:
            frame = np.empty((info.height, info.width, 3), dtype=np.uint8)
            view = memoryview(frame).cast("B")
            filled = 0
            while filled < info.frame_bytes:
                count = stream.readinto(view[filled:])
                if not count:
                    break
                filled += count
            if filled < info.frame_bytes:
                break  # end of stream (a trailing partial frame is dropped)
            yield frame
        if self._proc.wait() != 0:
            raise FFmpegError(
                f"ffmpeg failed while reading {self.path}:\n{_stderr_tail(self._log)}"
            )

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.kill()
            self._proc.stdout.close()
            self._proc.wait()
        if self._log is not None:
            self._log.close()


class FrameWriter:
    """Encode RGB frames to H.264, copying the audio of `audio_source` untouched."""

    def __init__(
        self,
        path: str | Path,
        info: VideoInfo,
        *,
        audio_source: str | Path | None = None,
        crf: int = 18,
        preset: str = "veryfast",
    ):
        self.path = Path(path)
        self.info = info
        self.audio_source = Path(audio_source) if audio_source else None
        self.crf = crf
        self.preset = preset
        self._proc: subprocess.Popen | None = None
        self._log = None

    def _command(self) -> list[str]:
        info = self.info
        command = [
            find_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{info.width}x{info.height}", "-r", str(info.fps),
            "-i", "-",
        ]
        if self.audio_source is not None:
            # "?" makes the audio optional: silent inputs just produce silent outputs.
            command += ["-i", str(self.audio_source), "-map", "0:v:0", "-map", "1:a?",
                        "-c:a", "copy"]
        if info.width % 2 or info.height % 2:
            # yuv420p needs even dimensions; pad by one pixel where necessary.
            command += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
        command += [
            "-c:v", "libx264", "-preset", self.preset, "-crf", str(self.crf),
            "-pix_fmt", "yuv420p",
            str(self.path),
        ]
        return command

    def __enter__(self) -> "FrameWriter":
        self._log = tempfile.TemporaryFile()
        self._proc = subprocess.Popen(
            self._command(), stdin=subprocess.PIPE, stderr=self._log
        )
        return self

    def _fail(self) -> FFmpegError:
        return FFmpegError(
            f"ffmpeg failed while writing {self.path}:\n{_stderr_tail(self._log)}"
        )

    def write(self, frame: np.ndarray) -> None:
        """Write one uint8 RGB frame of shape (height, width, 3)."""
        assert self._proc is not None, "FrameWriter must be used as a context manager"
        try:
            self._proc.stdin.write(np.ascontiguousarray(frame, dtype=np.uint8).data)
        except (BrokenPipeError, OSError):
            self._proc.wait()
            raise self._fail() from None

    def __exit__(self, exc_type, exc, tb) -> None:
        proc = self._proc
        try:
            if proc is None:
                return
            if exc_type is not None:
                # Something upstream failed: stop encoding, nothing to finalize.
                proc.kill()
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                proc.wait()
                return
            try:
                proc.stdin.close()
            except OSError:
                pass
            if proc.wait() != 0:
                raise self._fail()
        finally:
            if self._log is not None:
                self._log.close()
