"""PCG32 pseudo-random generator (O'Neill, pcg32 / XSH-RR).

The engine owns its PRNG instead of using :mod:`random`, so the stream is identical on every
Python version and platform and its state serialises exactly into JSON. The only consumer is
the gift announcement draw (R17); new consumers must be appended to the end of a turn's
draw order (see ADR 0001).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from .errors import InvalidStateError
from .types import JSONObject

_MASK64: Final = (1 << 64) - 1
_MASK32: Final = (1 << 32) - 1
_MULTIPLIER: Final = 6364136223846793005
MAX_SEED: Final = 1 << 63
"""Seeds are ints in ``[0, MAX_SEED)``."""


def _splitmix64(x: int) -> tuple[int, int]:
    """One SplitMix64 step: returns ``(output, next_state)``."""
    x = (x + 0x9E3779B97F4A7C15) & _MASK64
    z = x
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK64
    return z ^ (z >> 31), x


@dataclass(slots=True)
class Pcg32:
    """Mutable generator state: a 64-bit ``state`` and an odd 64-bit stream ``inc``."""

    state: int
    inc: int

    @classmethod
    def from_seed_and_stream(cls, init_state: int, init_seq: int) -> Pcg32:
        """Seed exactly like the reference ``pcg32_srandom(initstate, initseq)``."""
        rng = cls(0, ((init_seq << 1) | 1) & _MASK64)
        rng.next_u32()
        rng.state = (rng.state + init_state) & _MASK64
        rng.next_u32()
        return rng

    @classmethod
    def from_seed(cls, seed: int) -> Pcg32:
        """Seed from a match seed, mixed through SplitMix64 so nearby seeds diverge.

        Raises:
            TypeError: If ``seed`` is not an ``int``. ``bool`` is rejected too: replays
                store the seed as JSON, where ``true`` does not read back as an int.
            ValueError: If ``seed`` is not in ``[0, 2**63)``.
        """
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise TypeError(f"seed must be an int, got {type(seed).__name__}")
        if not 0 <= seed < MAX_SEED:
            raise ValueError(f"seed must be in [0, 2**63), got {seed}")
        init_state, x = _splitmix64(seed)
        init_seq, _ = _splitmix64(x)
        return cls.from_seed_and_stream(init_state, init_seq)

    def copy(self) -> Pcg32:
        """Independent copy with the same position in the stream."""
        return Pcg32(self.state, self.inc)

    def next_u32(self) -> int:
        """Next 32-bit output."""
        old = self.state
        self.state = (old * _MULTIPLIER + self.inc) & _MASK64
        xorshifted = (((old >> 18) ^ old) >> 27) & _MASK32
        rot = old >> 59
        return ((xorshifted >> rot) | (xorshifted << ((-rot) & 31))) & _MASK32

    def below(self, n: int) -> int:
        """Uniform int in ``[0, n)`` without modulo bias (rejection sampling)."""
        if not 0 < n <= _MASK32 + 1:
            raise ValueError(f"bound must be in [1, 2**32], got {n}")
        threshold = ((_MASK32 + 1) - n) % n
        while True:
            r = self.next_u32()
            if r >= threshold:
                return r % n

    def to_json(self) -> JSONObject:
        """Encode as hex strings: 64-bit ints are not exact in every JSON reader."""
        return {"state": f"{self.state:016x}", "inc": f"{self.inc:016x}"}

    @classmethod
    def from_json(cls, raw: object) -> Pcg32:
        """Decode the output of :meth:`to_json`.

        Raises:
            InvalidStateError: If ``raw`` is malformed.
        """
        if not isinstance(raw, dict):
            raise InvalidStateError(f"invalid rng state: {raw!r}")
        try:
            state, inc = int(raw["state"], 16), int(raw["inc"], 16)
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidStateError(f"invalid rng state: {raw!r}") from exc
        if not (0 <= state <= _MASK64 and 0 <= inc <= _MASK64 and inc & 1):
            raise InvalidStateError(f"invalid rng state: {raw!r}")
        return cls(state, inc)
