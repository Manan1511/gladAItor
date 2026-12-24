"""Fail closed before bot import if Linux did not apply the Docker limits."""

import os
import socket
from pathlib import Path


def check_isolation() -> None:
    """Check the worker's actual namespace, credentials, mounts and cgroup v2."""
    if (os.getuid(), os.getgid()) != (65532, 65532):
        raise RuntimeError("wrong worker identity")
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
    if int(status["CapBnd"], 16) or int(status["CapEff"], 16) or int(status["NoNewPrivs"]) != 1:
        raise RuntimeError("privilege restrictions missing")
    for _, name in socket.if_nameindex():
        if name != "lo" and int(Path("/sys/class/net", name, "flags").read_text(), 16) & 1:
            raise RuntimeError("unexpected active network interface")
    for path in ("/", "/submission"):
        if not os.statvfs(path).f_flag & os.ST_RDONLY:
            raise RuntimeError(f"writable mount at {path}")
    tmp = os.statvfs("/tmp")
    if tmp.f_blocks * tmp.f_frsize > 16 * 1024**2:
        raise RuntimeError("temporary storage limit missing")
    group = Path("/sys/fs/cgroup")
    quota, period = (group / "cpu.max").read_text().split()
    if int(quota) != int(period):
        raise RuntimeError("CPU quota missing")
    limits = {"memory.max": 512 * 1024**2, "memory.swap.max": 0, "pids.max": 64}
    for key, limit in limits.items():
        if int((group / key).read_text()) != limit:
            raise RuntimeError(f"unexpected {key}")
