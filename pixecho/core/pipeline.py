"""Connects the reader, the effect chain and the writer.

This is the single entry point for front ends: the CLI calls process_video(),
and a GUI can call exactly the same function with its own progress callback.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from pixecho.core.effects.base import Effect, to_uint8
from pixecho.core.errors import PixechoError
from pixecho.core.video_io import FrameReader, FrameWriter, VideoInfo, find_tool, probe

#: Called after every frame with (frames_done, estimated_total_or_None).
ProgressCallback = Callable[[int, "int | None"], None]

DEFAULT_MEMORY_LIMIT_MB = 3000


@dataclass(frozen=True)
class PipelineResult:
    info: VideoInfo
    frames: int
    buffer_bytes: int


def process_video(
    input_path: str | Path,
    output_path: str | Path,
    effects: Effect | Sequence[Effect],
    *,
    crf: int = 18,
    preset: str = "veryfast",
    overwrite: bool = False,
    memory_limit_mb: float | None = DEFAULT_MEMORY_LIMIT_MB,
    progress: ProgressCallback | None = None,
    on_start: Callable[[VideoInfo, int], None] | None = None,
) -> PipelineResult:
    """Apply one effect (or a chain) to a video, frame by frame.

    The original audio is copied into the output unchanged. Memory use is
    bounded by the effects' own history buffers; `memory_limit_mb` refuses to
    start when those would not fit (None disables the check).
    """
    input_path, output_path = Path(input_path), Path(output_path)
    chain = [effects] if isinstance(effects, Effect) else list(effects)

    find_tool("ffmpeg")
    info = probe(input_path)

    if output_path.exists():
        if output_path.resolve() == input_path.resolve():
            raise PixechoError("Output and input are the same file; choose another output path.")
        if not overwrite:
            raise PixechoError(f"{output_path} already exists (use --overwrite to replace it).")
    if not 0 <= crf <= 51:
        raise PixechoError(f"CRF must be between 0 and 51, got {crf}.")

    for effect in chain:
        effect.setup(info)
    buffer_bytes = sum(effect.memory_bytes(info) for effect in chain)
    if memory_limit_mb is not None and buffer_bytes > memory_limit_mb * 1024**2:
        raise PixechoError(
            f"The effect needs about {buffer_bytes / 1024**2:.0f} MB of frame history "
            f"for this {info.width}x{info.height} video, above the limit of "
            f"{memory_limit_mb:.0f} MB. Use a shorter delay or fewer repeats, "
            "or raise --max-memory."
        )
    if on_start is not None:
        on_start(info, buffer_bytes)

    frames = 0
    try:
        with FrameReader(input_path, info) as reader, FrameWriter(
            output_path, info, audio_source=input_path, crf=crf, preset=preset
        ) as writer:
            for frame in reader:
                for effect in chain:
                    frame = effect.process(frame)
                writer.write(to_uint8(frame))
                frames += 1
                if progress is not None:
                    progress(frames, info.frame_count)
    except BaseException:
        # Do not leave a truncated file behind on errors or Ctrl+C.
        output_path.unlink(missing_ok=True)
        raise
    finally:
        for effect in chain:
            effect.reset()  # release the history buffers

    if frames == 0:
        output_path.unlink(missing_ok=True)
        raise PixechoError(f"No video frames could be read from {input_path}.")
    return PipelineResult(info, frames, buffer_bytes)
