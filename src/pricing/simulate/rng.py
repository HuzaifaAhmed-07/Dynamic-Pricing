"""Independent random streams, so that changing one step does not change the others."""

import zlib

import numpy as np


def stream(seed: int, name: str, *numbers: int) -> np.random.Generator:
    """A generator that depends only on the seed, a step name and optional numbers."""
    return np.random.default_rng([seed, zlib.crc32(name.encode()), *numbers])
