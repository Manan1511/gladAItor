"""Launch and release one worker. Only the host-side Docker client sees Docker."""

from __future__ import annotations

import asyncio
import os
import secrets
import signal
import stat
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Literal, Protocol

from .archive import ArchiveSource

Backend = Literal["local", "docker"]
BotSource = str | Path | ArchiveSource
IMAGE = "gladaitor-worker:dev"
LABEL = "org.gladaitor.worker"
_MAX_BYTES = 16 * 1024 * 1024
_MAX_ENTRIES = 1024


class BackendError(RuntimeError):
    """The execution environment could not prepare or release a worker."""


class DockerCleanupError(BackendError):
    """Docker worker resources remain unconfirmed after bounded cleanup."""


class Execution(Protocol):
    """One owner per worker, including resources acquired before attachment."""

    @property
    def needs_cleanup(self) -> bool:
        """Whether cleanup still needs to release a resource beyond the CLI."""
        ...

    async def launch(
        self, path: Path | ArchiveSource, limit: int, buffer: int
    ) -> asyncio.subprocess.Process:
        """Return an attached, non-TTY JSONL transport."""
        ...

    async def exited(self, proc: asyncio.subprocess.Process) -> bool:
        """Confirm workload exit independently of the transport."""
        ...

    async def release(self) -> None:
        """Release resources even after a failed or cancelled launch."""
        ...


async def _spawn(
    args: list[str], buffer: int, env: dict[str, str] | None
) -> asyncio.subprocess.Process:
    return await asyncio.create_subprocess_exec(
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        limit=buffer,
        env=env,
        start_new_session=os.name == "posix",
    )


class LocalExecution:
    """Trusted interpreter with a dedicated POSIX process group."""

    def __init__(self) -> None:
        """Track the group even if the worker exits before its children."""
        self._group: int | None = None

    @property
    def needs_cleanup(self) -> bool:
        """Check whether the process group has been released."""
        return self._group is not None

    async def launch(
        self, path: Path | ArchiveSource, limit: int, buffer: int
    ) -> asyncio.subprocess.Process:
        """Start the installed workspace interpreter with a minimal environment."""
        if isinstance(path, ArchiveSource):
            raise BackendError("ZIP submissions require Docker")
        proc = await _spawn(
            [
                sys.executable,
                "-I",
                "-u",
                "-m",
                "gladaitor_runner.worker",
                "--bot",
                str(path),
                "--max-message-bytes",
                str(limit),
            ],
            buffer,
            {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ},
        )
        if os.name == "posix":
            self._group = proc.pid
        return proc

    async def exited(self, proc: asyncio.subprocess.Process) -> bool:
        """Allow the child watcher to catch up with EOF outside the action clock."""
        if proc.returncode is None:
            with suppress(TimeoutError):
                async with asyncio.timeout(0.25):
                    await proc.wait()
        return proc.returncode is not None

    async def release(self) -> None:
        """Stop descendants that kept the worker group and its pipes open."""
        if self._group is not None:
            with suppress(ProcessLookupError):
                os.killpg(self._group, signal.SIGKILL)
            self._group = None


def _copy_file(fd: int, name: str, target: Path, remaining: int) -> int:
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise BackendError("bot files must be regular, unlinked files")
    if info.st_size > remaining:
        raise BackendError("bot files exceed 16 MiB")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise BackendError("bot files changed while staging")
        data = stream.read(remaining + 1)
    remaining -= len(data)
    if remaining < 0:
        raise BackendError("bot files exceed 16 MiB")
    (target / name).write_bytes(data)
    (target / name).chmod(0o444)
    return remaining


def _snapshot(source: Path, root: Path) -> None:
    # Never expose the original directory, its submounts, sockets or symlink targets.
    if source.name == "main.py" and source.is_file():
        source = source.parent
    if not source.is_dir():
        raise BackendError("Docker requires a bot directory or main.py")
    root.mkdir()
    root.chmod(0o755)
    remaining = _MAX_BYTES
    device = source.stat().st_dev
    entries = 0

    def fail(error: OSError) -> None:
        raise error

    for folder, directories, files, fd in os.fwalk(source, onerror=fail):
        if len(Path(folder).relative_to(source).parts) > 32:
            raise BackendError("bot directory nesting exceeds 32")
        if os.fstat(fd).st_dev != device:
            raise BackendError("nested filesystems are not allowed")
        target = root / Path(folder).relative_to(source)
        directories[:] = [d for d in directories if not d.startswith(".") and d != "__pycache__"]
        entries += len(directories) + len(files)
        if entries > _MAX_ENTRIES:
            raise BackendError("too many bot files")
        for directory in directories:
            if not stat.S_ISDIR(os.stat(directory, dir_fd=fd, follow_symlinks=False).st_mode):
                raise BackendError("linked bot directories are not allowed")
            (target / directory).mkdir()
            (target / directory).chmod(0o755)
        for name in files:
            if name.startswith("."):
                continue
            remaining = _copy_file(fd, name, target, remaining)
    if not (root / "main.py").is_file():
        raise BackendError("missing bot main.py")


def _docker(*args: str) -> str:
    # Only management commands use captured output. Worker streams stay on _spawn.
    try:
        result = subprocess.run(
            ["docker", *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise BackendError(f"Docker {args[0]} unavailable or timed out") from exc
    if result.returncode:
        detail = result.stderr[:350].decode(errors="replace").strip()
        raise BackendError(f"Docker {args[0]} failed: {detail}")
    return result.stdout.decode().strip()


class DockerExecution:
    """Create first, then attach by immutable container ID. Never run a shell."""

    def __init__(self) -> None:
        """Allocate an ownership label before any daemon operation."""
        self.name = "gladaitor-" + secrets.token_hex(16)
        self._temp: tempfile.TemporaryDirectory[str] | None = None
        self._creating: asyncio.Task[None] | None = None
        self._id = ""
        self._attempted = False

    @property
    def needs_cleanup(self) -> bool:
        """The attach client's exit alone does not imply container removal."""
        return self._temp is not None or self._attempted

    def _create(self, path: Path | ArchiveSource, limit: int) -> None:
        self._temp = tempfile.TemporaryDirectory(prefix="gladaitor-")
        root = Path(self._temp.name).resolve() / "bot"
        if isinstance(path, ArchiveSource):
            path.stage(root)
        else:
            _snapshot(path, root)
        if any(c in str(root) for c in ',"\r\n'):
            raise BackendError("unsupported temporary mount path")
        # Docker CLI can inject proxy credentials configured on the host.
        proxy = [
            f"--env={key}="
            for p in ("http", "https", "ftp", "all", "no")
            for key in (p + "_proxy", p.upper() + "_PROXY")
        ]
        self._attempted = True
        self._id = _docker(
            "create",
            "--pull=never",
            "--interactive",
            "--init",
            "--name",
            self.name,
            "--label",
            f"{LABEL}={self.name}",
            "--user=65532:65532",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges=true",
            "--cpus=1",
            "--memory=512m",
            "--memory-swap=512m",
            "--pids-limit=64",
            "--ipc=none",
            "--ulimit=core=0:0",
            "--log-driver=none",
            "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=16m,mode=1777",
            "--mount",
            f"type=bind,src={root},dst=/submission,readonly,bind-recursive=disabled",
            *proxy,
            IMAGE,
            "--check-isolation",
            "--max-message-bytes",
            str(limit),
        )

    async def launch(
        self, path: Path | ArchiveSource, limit: int, buffer: int
    ) -> asyncio.subprocess.Process:
        """Keep ownership of a late create result even when startup is cancelled."""
        self._creating = asyncio.create_task(asyncio.to_thread(self._create, path, limit))
        await asyncio.shield(self._creating)
        return await _spawn(
            ["docker", "start", "--attach", "--interactive", self._id], buffer, None
        )

    def _remove(self, *, reconcile: bool = False) -> None:
        if self._attempted:
            # A client timeout may have lost a create or removal response.
            # Confirm absence by exact ownership label, and remove only by ID.
            container = self._id
            if reconcile or not container:
                container = _docker(
                    "ps", "-aq", "--no-trunc", "--filter", f"label={LABEL}={self.name}"
                )
            if container:
                self._id = container
                _docker("rm", "--force", container)
            self._id = ""
            self._attempted = False

    def _remove_with_retry(self) -> None:
        try:
            self._remove()
        except BackendError as first:
            try:
                self._remove(reconcile=True)
            except BackendError as second:
                identity = f"{LABEL}={self.name}"
                if self._id:
                    identity += f" (container {self._id})"
                raise DockerCleanupError(
                    f"cleanup uncertain for {identity}. First attempt: {first}. Retry: {second}"
                ) from second

    async def exited(self, proc: asyncio.subprocess.Process) -> bool:
        """A disconnected attach client is not evidence of a participant crash."""
        # Losing the client can close stdin and cause an otherwise healthy
        # container to exit cleanly. The client must report the same status.
        try:
            async with asyncio.timeout(1):
                code = await proc.wait()
        except TimeoutError:
            return False
        if code < 0:
            return False
        state = await asyncio.to_thread(
            _docker,
            "inspect",
            "--format",
            "{{.State.Status}}|{{.State.Error}}|{{.State.ExitCode}}",
            self._id,
        )
        return state == f"exited||{code}"

    async def release(self) -> None:
        """Join any in-progress create before removing this specific workload."""
        if self._creating is not None:
            await asyncio.gather(self._creating, return_exceptions=True)
        error = None
        try:
            await asyncio.to_thread(self._remove_with_retry)
        except DockerCleanupError as exc:
            error = exc
        if self._temp is not None:
            try:
                await asyncio.to_thread(self._temp.cleanup)
            except OSError as exc:
                message = f"could not clear staging for {LABEL}={self.name}: {exc}"
                if error is None:
                    raise DockerCleanupError(message) from exc
                raise DockerCleanupError(f"{error}. {message}") from error
            else:
                self._temp = None
        if error is not None:
            raise error


def execution_for(backend: Backend) -> Execution:
    """Select explicitly. Never fall back to local when Docker fails."""
    if backend == "local":
        return LocalExecution()
    if backend == "docker":
        if os.name != "posix":
            raise ValueError("Docker execution needs a macOS or Linux host")
        return DockerExecution()
    raise ValueError("unsupported execution backend")
