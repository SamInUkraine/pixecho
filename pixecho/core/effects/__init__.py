"""Effects. Register new ones in EFFECTS so front ends can discover them."""

from pixecho.core.effects.base import Effect, to_uint8
from pixecho.core.effects.echo import EchoEffect
from pixecho.core.effects.reverb import ReverbEffect

EFFECTS: dict[str, type[Effect]] = {
    EchoEffect.name: EchoEffect,
    ReverbEffect.name: ReverbEffect,
}

__all__ = ["EFFECTS", "EchoEffect", "Effect", "ReverbEffect", "to_uint8"]
