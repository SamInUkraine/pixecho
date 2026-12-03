"""Exceptions raised by the core. Front ends catch PixechoError and show its text."""


class PixechoError(Exception):
    """Base class for every error the user can reasonably be told about."""


class FFmpegNotFoundError(PixechoError):
    """ffmpeg or ffprobe is not installed or not on PATH."""


class FFmpegError(PixechoError):
    """ffmpeg or ffprobe ran but failed."""
