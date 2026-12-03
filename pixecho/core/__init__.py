"""Processing core. Has no dependency on the CLI, so a GUI can call it directly."""

from pixecho.core.errors import FFmpegError, FFmpegNotFoundError, PixechoError
from pixecho.core.pipeline import PipelineResult, process_video
from pixecho.core.timespec import Delay, parse_delay
from pixecho.core.video_io import VideoInfo, probe

__all__ = [
    "Delay",
    "FFmpegError",
    "FFmpegNotFoundError",
    "PipelineResult",
    "PixechoError",
    "VideoInfo",
    "parse_delay",
    "probe",
    "process_video",
]
