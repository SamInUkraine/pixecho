"""Common interface for all effects.

Frame contract
--------------
* A frame is a numpy array of shape (height, width, 3), RGB order.
* Values use the 0..255 scale. The input is uint8 (straight from the decoder)
  or float32 (the output of a previous effect in a chain).
* An effect returns a new float32 array on the same scale. It may leave values
  outside 0..255; the pipeline clips and rounds once, at the very end.
* Effects are streaming and causal: process() is called once per frame, in
  order, and the effect keeps whatever history it needs as internal state.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np

from pixecho.core.video_io import VideoInfo


class Effect(ABC):
    """Base class for a streaming, frame-by-frame effect."""

    #: Short identifier used in the registry and in messages.
    name: str = "effect"

    def setup(self, info: VideoInfo) -> None:
        """Called once before the first frame with the video's properties.

        Override to resolve anything that depends on frame rate or frame size
        (for example a delay given in seconds).
        """

    @abstractmethod
    def process(self, frame: np.ndarray) -> np.ndarray:
        """Take the next frame, return the processed frame (float32, 0..255 scale)."""

    def reset(self) -> None:
        """Forget all history so the effect can be reused on another video."""

    def describe(self) -> str:
        """One-line summary of the resolved settings, shown before processing."""
        return self.name

    def memory_bytes(self, info: VideoInfo) -> int:
        """Estimated size of the internal buffers for this video, in bytes."""
        return 0


def to_uint8(frame: np.ndarray) -> np.ndarray:
    """Round and clip a frame to uint8 for encoding."""
    if frame.dtype == np.uint8:
        return frame
    out = np.clip(frame, 0.0, 255.0)
    out += 0.5
    return out.astype(np.uint8)
