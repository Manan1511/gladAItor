"""Server settings. Secrets only ever come from the environment."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path


class SettingsError(ValueError):
    """The server cannot start safely with these settings."""


@dataclass(frozen=True)
class Settings:
    """Everything the server needs to know at startup."""

    data: Path
    admin_password: str = field(repr=False)
    host_token: str = field(repr=False)
    web: Path | None = None
    """The built site (``web/dist``). Without it the server only answers the API."""
    secure_cookies: bool = True
    """Off only for development over plain HTTP."""
    max_upload: int = 6 * 1024**2
    """A 5 MB bot never needs a bigger ZIP; the match machine checks the unzipped size."""
    upload_interval: float = 30.0
    """Seconds a team waits between uploads."""
    long_poll: float = 25.0
    """Seconds a request for the next job is held open when there is none."""

    def __post_init__(self) -> None:
        """Refuse secrets that could be guessed over the internet."""
        if len(self.admin_password) < 12:
            raise SettingsError("GLADAITOR_ADMIN_PASSWORD needs at least 12 characters")
        if len(self.host_token) < 32:
            raise SettingsError("GLADAITOR_HOST_TOKEN needs at least 32 characters")
        if self.web is not None and not (self.web / "index.html").is_file():
            raise SettingsError(f"{self.web} has no index.html: build the site first")


def from_environment(
    data: Path,
    *,
    web: Path | None = None,
    development: bool = False,
    environ: Mapping[str, str] = os.environ,
) -> Settings:
    """Read the secrets from the environment.

    Raises:
        SettingsError: If one is missing or too short.
    """
    return Settings(
        data=data,
        admin_password=environ.get("GLADAITOR_ADMIN_PASSWORD", ""),
        host_token=environ.get("GLADAITOR_HOST_TOKEN", ""),
        web=web,
        secure_cookies=not development,
    )
