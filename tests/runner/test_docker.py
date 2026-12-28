"""Real opt-in Docker Desktop / Linux checks. Build runner/Dockerfile first."""

import asyncio
import errno
import json
import os
import subprocess
from pathlib import Path

import pytest

import gladaitor_engine as ge
from gladaitor_runner import BotProcess
from gladaitor_runner.execution import LABEL
from gladaitor_runner.match import run_match
from gladaitor_runner.process import BotLoadError, RequestTimeoutError, StartupTimeoutError
from gladaitor_runner.tournament import run_tournament

pytestmark = pytest.mark.skipif(
    os.getenv("GLADAITOR_DOCKER_TESTS") != "1", reason="requires Docker and the built worker image"
)
EXAMPLES = Path(__file__).resolve().parents[2] / "runner" / "examples"


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=10).strip()


def absent(worker):
    assert not docker("ps", "-aq", "--filter", f"label={LABEL}={worker._execution.name}")
    assert not worker._execution.needs_cleanup


def test_container_policy_and_persistent_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("GLADAITOR_HOST_SENTINEL", "private")
    (tmp_path / ".env").write_text("fake")
    (tmp_path / "helper.py").write_text("VALUE = 7")
    (tmp_path / "main.py").write_text("""
import errno,os,socket
from pathlib import Path
import helper
LOADOUT={"weapon":"axe"}
count=0
def act(obs):
    global count
    count+=1
    if count > 1: return [count,os.getpid(),helper.VALUE]
    status=dict(line.split(':',1) for line in Path('/proc/self/status').read_text().splitlines())
    resources={f:Path('/sys/fs/cgroup',f).read_text().strip()
               for f in ['cpu.max','memory.max','memory.swap.max','pids.max']}
    writes={}
    for path in ['/submission/main.py','/opt/probe','/tmp/test']:
        try:
            with open(path,'ab') as stream: stream.write(b'x')
            writes[path]=0
        except OSError as e: writes[path]=e.errno
    try:
        with open('/tmp/capacity','wb') as out:
            for _ in range(17): out.write(b'x'*(1024*1024))
        full=False
    except OSError as e: full=e.errno==errno.ENOSPC
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        unreachable=sock.connect_ex(('192.0.2.1',9)) == errno.ENETUNREACH
    return dict(pid=os.getpid(),uid=os.getuid(),gid=os.getgid(),
        caps=int(status['CapEff'],16),bound=int(status['CapBnd'],16),nnp=int(status['NoNewPrivs']),
        resources=resources,writes=writes,full=full,
        unreachable=unreachable, nets=[name for _,name in socket.if_nameindex()
            if int(Path('/sys/class/net',name,'flags').read_text(),16)&1],
        leaked=any(os.path.exists(p) for p in ['/var/run/docker.sock','/run/docker.sock',
                    '/submission/.env','/root/.docker']) or 'GLADAITOR_HOST_SENTINEL' in os.environ
                    or any(v for k,v in os.environ.items() if k.lower().endswith('_proxy')))
""")

    async def check():
        worker = BotProcess(tmp_path, backend="docker")
        try:
            await worker.start()
            policy = json.loads(
                docker("inspect", "--format", "{{json .HostConfig}}", worker._execution.name)
            )
            assert policy["NetworkMode"] == "none"
            assert policy["ReadonlyRootfs"] and not policy["Privileged"]
            assert policy["NanoCpus"] == 10**9
            assert policy["Memory"] == policy["MemorySwap"] == 512 * 1024**2
            assert policy["PidsLimit"] == 64
            assert policy["CapDrop"] == ["ALL"]
            mounts = json.loads(
                docker("inspect", "--format", "{{json .Mounts}}", worker._execution.name)
            )
            assert [(m["Destination"], m["RW"]) for m in mounts if m["Type"] == "bind"] == [
                ("/submission", False)
            ]
            try:
                info = await worker.request_action({})
            except Exception:
                print(worker.stderr_text)
                raise
            print(info)
            assert info["uid"] == info["gid"] == 65532
            assert info["nets"] == ["lo"] and info["unreachable"]
            assert info["caps"] == info["bound"] == 0 and info["nnp"] == 1
            assert not info["leaked"]
            # A read-only bind mount refuses with EACCES when the file mode already denies the
            # worker (seen with a Linux runner host) and with EROFS otherwise. Both refuse it.
            assert info["writes"].pop("/submission/main.py") in (errno.EACCES, errno.EROFS)
            assert info["writes"] == {"/opt/probe": errno.EROFS, "/tmp/test": 0}
            assert info["full"]
            cpu = info["resources"].pop("cpu.max").split()
            assert int(cpu[0]) == int(cpu[1])
            assert info["resources"] == {
                "memory.max": str(512 * 1024**2),
                "memory.swap.max": "0",
                "pids.max": "64",
            }
            assert await worker.request_action({}) == [2, info["pid"], 7]
        finally:
            await worker.close()
            absent(worker)

    asyncio.run(check())


@pytest.mark.parametrize("case", ["timeout", "cancel", "startup", "broken", "client"])
def test_container_removed_with_descendants(tmp_path, case):
    (tmp_path / "main.py").write_text(
        """
import subprocess,time,sys,signal
LOADOUT={'weapon':'axe'}
signal.signal(signal.SIGTERM,signal.SIG_IGN)
child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'],start_new_session=True)
print('loaded')
if CASE=='startup': time.sleep(30)
if CASE=='broken': raise RuntimeError('import failed')
def act(obs):
    print('busy')
    time.sleep(30)
""".replace("CASE", repr(case))
    )

    async def check():
        worker = BotProcess(
            tmp_path,
            backend="docker",
            startup_timeout=1 if case == "startup" else 5,
            action_timeout=0.2 if case == "timeout" else 5,
            shutdown_timeout=0.2,
        )
        try:
            if case in ("startup", "broken"):
                with pytest.raises(StartupTimeoutError if case == "startup" else BotLoadError):
                    await worker.start()
            else:
                await worker.start()
                if case == "timeout":
                    with pytest.raises(RequestTimeoutError):
                        await worker.request_action({})
                if case == "cancel":
                    task = asyncio.create_task(worker.request_action({}))
                    async with asyncio.timeout(4):
                        while "busy" not in worker.stderr_text:
                            await asyncio.sleep(0.01)
                    task.cancel()
                    await asyncio.sleep(0.03)
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
                if case == "client":
                    worker._proc.kill()
                    await worker._proc.wait()
        finally:
            await worker.close()
            await worker.close()
            absent(worker)
            assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(check())


def test_docker_replay_parity_and_cup(tmp_path):
    paths = [EXAMPLES / name for name in ("charger", "sentinel", "idle")]

    async def play():
        paths_by_backend = []
        for backend in ("local", "docker"):
            game = await run_match(
                *paths[:2], seed=42, backend=backend, replay=tmp_path / (backend + ".json.gz")
            )
            assert ge.verify_replay(ge.load_replay(game.replay)) == game.result
            paths_by_backend.append(game.replay.read_bytes())
        assert paths_by_backend[0] == paths_by_backend[1]
        out = tmp_path / "cup"
        rows = await run_tournament(paths, backend="docker", output=out, seed=42)
        assert not any(row.failed for row in rows)
        report = json.loads((out / "results.json").read_text())
        assert report["backend"] == "docker"
        assert len(report["matches"]) == 3
        for game in report["matches"]:
            assert (
                ge.verify_replay(ge.load_replay(out / game["replay"])).to_json() == game["result"]
            )

    asyncio.run(play())


@pytest.mark.parametrize("case", ["crash", "exit", "timeout", "client"])
def test_competition_recovery_and_transport_attribution(tmp_path, monkeypatch, case):
    from gladaitor_runner.competition import CompetitionPolicy
    from gladaitor_runner.match import MatchError

    path = tmp_path / "game.json.gz"
    (tmp_path / "main.py").write_text(
        "import os\nLOADOUT={'weapon':'axe'}\ndef act(obs): os._exit(23)"
    )
    workers = []
    original = BotProcess.start

    async def track(self):
        workers.append(self)
        gear = await original(self)
        if case == "client" and self._path.name == "idle":
            self._proc.kill()
            await self._proc.wait()
        return gear

    monkeypatch.setattr(BotProcess, "start", track)
    left = tmp_path if case == "exit" else EXAMPLES / ("slow" if case == "timeout" else "crash")
    policy = CompetitionPolicy(action_ms=100, timeout_limit=2, crash_limit=2)

    async def check():
        try:
            match = run_match(
                left, EXAMPLES / "idle", backend="docker", competition=policy, replay=path
            )
            if case == "client":
                with pytest.raises(MatchError) as error:
                    await match
                assert [(f.side, f.kind) for f in error.value.failures] == [("B", "TransportError")]
                assert not path.exists()
            else:
                game = await match
                assert game.result.reason is ge.ResultReason.FORFEIT
                assert game.result.winner is ge.Side.B
                assert game.accounting["A"]["restarts"] == 1
                assert game.accounting["A"]["timeouts" if case == "timeout" else "crashes"] == 2
                assert game.accounting["B"]["restarts"] == 0
                assert ge.verify_replay(ge.load_replay(path)) == game.result
                assert len(workers) == 3
        finally:
            for worker in workers:
                absent(worker)

    asyncio.run(check())


def test_cancel_competition_during_docker_restart(tmp_path, monkeypatch):
    from gladaitor_runner.competition import CompetitionPolicy

    workers = []
    original = BotProcess.start

    async def track(self):
        workers.append(self)
        return await original(self)

    monkeypatch.setattr(BotProcess, "start", track)
    (tmp_path / "main.py").write_text("""
import time
LOADOUT={'weapon':'axe'}
def act(obs):
    if obs['turn']==1:
        raise RuntimeError
    print('second attempt')
    time.sleep(10)
""")
    path = tmp_path / "cancelled.json"

    async def check():
        task = asyncio.create_task(
            run_match(
                tmp_path,
                EXAMPLES / "idle",
                backend="docker",
                competition=CompetitionPolicy(action_ms=5000),
                replay=path,
            )
        )
        try:
            async with asyncio.timeout(15):
                while not any("second attempt" in b.stderr_text for b in workers):
                    if task.done():
                        pytest.fail(str(task.exception()))
                    await asyncio.sleep(0.02)
            assert len(workers) == 3
        finally:
            task.cancel()
            await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            for worker in workers:
                absent(worker)
        assert not path.exists()

    asyncio.run(check())
