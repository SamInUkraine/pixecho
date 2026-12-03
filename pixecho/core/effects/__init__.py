"""Effects. Register new ones in EFFECTS so front ends can discover them."""

from pixecho.core.effects.base import Effect, to_uint8
from pixecho.core.effects.echo import EchoEffect

EFFECTS: dict[str, type[Effect]] = {
    EchoEffect.name: EchoEffect,
}

__all__ = ["EFFECTS", "EchoEffect", "Effect", "to_uint8"]
