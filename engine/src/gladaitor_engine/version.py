"""Version numbers carried by every observation and replay."""

from typing import Final

ENGINE_VERSION: Final = "0.1.0"
"""SemVer of the engine package (tags are ``engine-vX.Y.Z``)."""

SCHEMA_VERSION: Final = 1
"""Version of the JSON contracts in ``schemas/``. Bumped on any breaking shape change."""
