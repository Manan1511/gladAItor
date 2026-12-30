"""The match machine agent against the real web server and the real runner."""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import zipfile
from pathlib import Path

import httpx
import pytest

import gladaitor_engine as ge
from gladaitor_host.__main__ import check_server, open_event
from gladaitor_host.agent import Agent, AgentStoppedError
from gladaitor_host.work import describe
from gladaitor_runner.archive import ArchiveSource
from gladaitor_runner.event import Event, EventConfig, EventError
from gladaitor_runner.match import Failure, MatchError, run_match
from gladaitor_server.app import create_app
from gladaitor_server.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "runner" / "examples"
TOKEN = "t" * 40
DOCKER = os.environ.get("GLADAITOR_DOCKER_TESTS") == "1"
BOTS = {"charger": EXAMPLES / "charger"} | {
    name: ROOT / "bots" / name for name in ("simple", "careful", "random_bot")
}
TEAMS = {"red": "charger", "blue": "simple", "green": "random_bot", "gold": "careful"}


def bot_zip(name: str, marker: str = "") -> bytes:
    source = (BOTS[name] / "main.py").read_text(encoding="utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("main.py", f"{source}\n# {marker}\n")
    return buffer.getvalue()


class Flaky(httpx.AsyncBaseTransport):
    """The network to the server. ``down`` requests fail; ``lost`` answers never arrive."""

    def __init__(self, app):
        self._inner = httpx.ASGITransport(app=app)
        self.down = 0
        self.lost: set[str] = set()

    async def handle_async_request(self, request):
        if self.down:
            self.down -= 1
            raise httpx.ConnectError("the server is down")
        response = await self._inner.handle_async_request(request)
        for ending in list(self.lost):
            if request.url.path.endswith(ending):
                self.lost.remove(ending)
                raise httpx.ReadError("the connection dropped")
        return response


class Setup:
    """A server, an event and the agent between them."""

    def __init__(self, tmp_path, backend="local", token=TOKEN):
        settings = Settings(
            tmp_path / "data", "correct horse battery", TOKEN, upload_interval=0, long_poll=0
        )
        self.app = create_app(settings)
        self.arena = self.app.state.arena
        self.root = tmp_path / "event"
        self.backups = tmp_path / "backup"
        config = EventConfig("test", 7, backend, practice_games=1, checkpoint_repetitions=1)
        Event.create(self.root, config, [EXAMPLES / "idle"])
        self.network = Flaky(self.app)
        self.client = httpx.AsyncClient(
            transport=self.network,
            base_url="http://testserver",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.new_agent()

    def new_agent(self):
        self.agent = Agent(self.client, self.root, backups=self.backups, retry_delay=0.01)

    def enter(self, name, bot):
        if name not in self.arena.state.teams:
            self.arena.create_team(name)
        return self.arena.receive_upload(name, bot_zip(bot, name))

    async def work(self):
        """Run the agent until nothing is waiting."""

        async def stop_when_idle():
            outbox = self.root.with_name("event.outbox")
            while any(j.state in ("waiting", "running") for j in self.arena.state.jobs) or any(
                outbox.glob("*.json")
            ):
                await asyncio.sleep(0.01)
            self.agent.stop()

        watcher = asyncio.create_task(stop_when_idle())
        try:
            await asyncio.wait_for(self.agent.run(), 300)
        finally:
            watcher.cancel()
        self.new_agent()

    def states(self):
        return [(j.kind, j.state, j.error) for j in self.arena.state.jobs]


async def play_event(setup):
    for name, bot in TEAMS.items():
        setup.enter(name, bot)
    await setup.work()
    for kind in ("lock", "round_one", "bracket", "backup"):
        setup.arena.request(kind)
        await setup.work()


def test_large_result_is_sent_as_chunks(tmp_path):
    setup = Setup(tmp_path)
    job = setup.arena.request("backup")
    setup.arena.next_job(None, None)
    outbox = tmp_path / f"{job.id}.json"
    outbox.write_text(
        json.dumps({"report": {"ok": True, "padding": "x" * (3 * 1024**2)}, "replays": {}}),
        encoding="utf-8",
    )
    asyncio.run(setup.agent._deliver(outbox))
    assert not outbox.exists()
    assert setup.arena.job(job.id).state == "done"


def check_event(setup):
    assert {state for _, state, _ in setup.states()} == {"done"}, setup.states()
    assert setup.arena.state.steps == ["lock", "round_one", "bracket"]
    runs = list(setup.arena.runs.values())
    assert [r["kind"] for r in runs] == ["round_one", "bracket"]
    names = {*TEAMS, "house:idle"}
    for run in runs:
        for match in run["matches"]:
            assert {match["A"], match["B"]} <= names
            if match.get("replay"):
                replay = setup.arena.root / "replays" / run["job"] / match["replay"]
                assert ge.verify_replay(ge.load_replay(replay)).to_json() == match["result"]
    event = Event.open(setup.root)
    first, bracket = runs
    assert len(first["matches"]) == 6
    assert "bot" not in first["standings"][0]
    # The server counts the matches shown so far by itself: at the end both must agree.
    setup.arena.state.revealed = 6
    shown = setup.arena.standings_page()["round_one"]
    assert [{k: row[k] for k in sorted(row)} for row in shown["standings"]] == [
        {k: row[k] for k in sorted(row)} for row in first["standings"]
    ]
    assert bracket["bracket"]["champion"] == event.state.bracket["champion"]
    assert (setup.backups / "state.json").exists()
    assert not setup.arena.state.elo


def test_a_whole_event_runs_through_the_server(tmp_path):
    setup = Setup(tmp_path)
    asyncio.run(play_event(setup))
    check_event(setup)


@pytest.mark.parametrize(
    "backend",
    [
        "local",
        pytest.param("docker", marks=pytest.mark.skipif(not DOCKER, reason="requires Docker")),
    ],
)
def test_live_round_runs_turns_before_publishing_results(tmp_path, monkeypatch, backend):
    setup = Setup(tmp_path, backend)
    director = setup.app.state.director
    monkeypatch.setattr("gladaitor_host.agent.LIVE_DELAYS", {})
    monkeypatch.setattr("gladaitor_host.agent.LIVE_FINAL_TURN", 0)
    from gladaitor_server.access import Viewer
    from gladaitor_server.stage import Director

    updates = []
    original = director.live_update
    fail_once = True

    async def fail_first_bracket_fight(*args, **kwargs):
        nonlocal fail_once
        if fail_once and "bracket-" in str(kwargs["replay"]):
            fail_once = False
            raise MatchError([Failure("startup", "WorkerExitedError", "test failure", "A")])
        return await run_match(*args, **kwargs)

    monkeypatch.setattr("gladaitor_runner.match.run_match", fail_first_bracket_fight)

    def observe(job, fight, index, phase, data):
        answer = original(job, fight, index, phase, data)
        public, admin = director.page(Viewer()), director.page(Viewer("admin"))
        assert public["match"] == admin["match"]
        assert public["next"] is None
        assert not setup.arena.admin_matches() or all(
            m["kind"] != public["match"]["kind"] for m in setup.arena.admin_matches()
        )
        if phase == "turn":
            assert public["match"]["result"] is None
            assert director.turns(fight, data["turn"] - 1)["turns"] == [data]
            assert len(director.turns(fight, data["turn"])["turns"]) == 0
            if data["turn"] == 1:
                assert Director(setup.arena).turns(fight, 0)["turns"] == [data]
        if phase == "result":
            assert public["match"]["result"] == data["result"]
        if phase == "ruling" and admin.get("ruling"):
            assert "ruling" not in public and public["match"]["result"] is None
            assert admin["ruling"]["offered"] == "B"
            director.live_rule(fight, "again")
        updates.append(phase)
        return answer

    monkeypatch.setattr(director, "live_update", observe)

    async def scenario():
        for name in ("red", "blue"):
            setup.enter(name, TEAMS[name])
        await setup.work()
        setup.arena.request("lock")
        await setup.work()
        setup.arena.request("round_one", live=True)
        assert setup.arena.next_job(None, None) is None  # an old host cannot claim it
        await setup.work()
        assert setup.arena.refusal("round_two") == "fewer than eight qualifiers: start round three"
        setup.arena.request("round_three", live=True)
        await setup.work()

    asyncio.run(scenario())
    assert updates[:3] == ["intro", "start", "turn"]
    assert updates[-1] == "result"
    assert "ruling" in updates
    assert director.live is None
    assert setup.arena.standings_page()["round_one"]["played"] == 1
    assert setup.arena.run_page("round_one")[0]["has_replay"]
    assert setup.arena.standings_page()["bracket"]["champion"] in {"red", "blue"}


def test_a_disqualified_champion_is_replaced_through_the_server(tmp_path):
    setup = Setup(tmp_path)

    async def scenario():
        await play_event(setup)
        champion = setup.arena.latest("bracket")["bracket"]["champion"]
        setup.arena.set_disqualified(champion, True)
        setup.arena.request("bracket")
        await setup.work()
        return champion

    champion = asyncio.run(scenario())
    assert {state for _, state, _ in setup.states()} == {"done"}, setup.states()
    again = setup.arena.latest("bracket")
    assert again["bracket"]["champion"] not in (None, champion)
    assert all(champion not in (m["A"], m["B"]) for m in again["matches"])
    for match in again["matches"]:
        assert (setup.arena.root / "replays" / again["job"] / match["replay"]).exists()


@pytest.mark.parametrize(
    "backend",
    [
        "local",
        pytest.param(
            "docker",
            marks=pytest.mark.skipif(
                not DOCKER, reason="requires Docker and the built worker image"
            ),
        ),
    ],
)
def test_a_no_show_is_settled_through_the_server(tmp_path, monkeypatch, backend):
    setup = Setup(tmp_path, backend)
    real, broken = run_match, {"red"}

    async def flaky(a, b, **options):
        for side, bot in (("A", a), ("B", b)):
            if isinstance(bot, ArchiveSource):
                is_broken = any(
                    upload.team in broken and upload.sha256 == bot.digest
                    for upload in setup.arena.state.uploads.values()
                )
            else:
                is_broken = Path(bot).parent.name in broken
            if is_broken:
                raise MatchError([Failure("startup", "WorkerExitedError", "gone", side)])
        return await real(a, b, **options)

    def open_matches():
        return setup.arena.admin_page()["undecided"]

    async def scenario():
        for name, bot in TEAMS.items():
            setup.enter(name, bot)
        await setup.work()
        monkeypatch.setattr("gladaitor_runner.tournament.run_match", flaky)
        monkeypatch.setattr("gladaitor_runner.event.run_match", flaky)
        for kind in ("lock", "round_one"):
            setup.arena.request(kind)
            await setup.work()
        assert [m[m["awarded"]] != "red" for m in open_matches()] == [True] * 3
        setup.arena.rule(open_matches()[0]["id"], "win")
        setup.arena.rule(open_matches()[0]["id"], "nobody")
        await setup.work()
        broken.clear()
        setup.arena.rule(open_matches()[0]["id"], "again")
        await setup.work()
        assert open_matches() == []
        broken.add("red")
        setup.arena.request("bracket")
        await setup.work()
        broken.clear()
        while open_matches():
            setup.arena.rule(open_matches()[0]["id"], "again")
            await setup.work()

    asyncio.run(scenario())
    assert {state for _, state, _ in setup.states()} == {"done"}, setup.states()
    first, bracket = setup.arena.latest("round_one"), setup.arena.latest("bracket")
    assert [bool(m.get("replay")) for m in first["matches"]].count(False) == 2
    for run in (first, bracket):
        for match in run["matches"]:
            if match.get("replay"):
                assert (setup.arena.root / "replays" / run["job"] / match["replay"]).exists()
    setup.arena.state.revealed = 6
    shown = setup.arena.standings_page()["round_one"]["standings"]
    assert [{k: row[k] for k in sorted(row)} for row in shown] == [
        {k: row[k] for k in sorted(row)} for row in first["standings"]
    ]


@pytest.mark.skipif(not DOCKER, reason="requires Docker and the built worker image")
def test_a_whole_event_runs_in_docker(tmp_path):
    setup = Setup(tmp_path, "docker")
    asyncio.run(play_event(setup))
    check_event(setup)


@pytest.mark.parametrize(
    "backend",
    [
        "local",
        pytest.param(
            "docker",
            marks=pytest.mark.skipif(
                not DOCKER, reason="requires Docker and the built worker image"
            ),
        ),
    ],
)
def test_team_upload_through_http_to_validation(tmp_path, backend):
    setup = Setup(tmp_path, backend)

    async def scenario():
        team = setup.arena.create_team("red")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=setup.app), base_url="https://testserver"
        ) as browser:
            headers = {"Origin": "https://testserver"}
            signed_in = await browser.post(
                "/api/session/team", json={"team": "red", "code": team.code}, headers=headers
            )
            assert signed_in.status_code == 200
            response = await browser.post(
                "/api/team/uploads", content=bot_zip("charger", "browser"), headers=headers
            )
            assert response.status_code == 201, response.text
            await setup.work()
            page = (await browser.get("/api/team")).json()
            assert page["uploads"][0]["status"] == "accepted"
            assert page["matches"] == []
            assert await setup.agent._next_job() is None

    asyncio.run(scenario())


def test_lost_connections_never_repeat_or_lose_a_submission(tmp_path):
    setup = Setup(tmp_path)

    async def scenario():
        setup.enter("red", "charger")
        setup.network.down = 3
        setup.network.lost = {"/jobs/next", "/result"}
        await setup.work()

    asyncio.run(scenario())
    assert not setup.network.lost and not setup.network.down
    assert [s[:2] for s in setup.states()] == [("submit", "done")]
    assert len(Event.open(setup.root).state.teams["red"].submissions) == 1
    assert list(setup.root.with_name("event.outbox").iterdir()) == []


def test_live_turn_read_timeout_retries_the_same_update(tmp_path, monkeypatch):
    requests = []
    monkeypatch.setattr("gladaitor_host.agent.LIVE_DELAYS", {})
    monkeypatch.setattr("gladaitor_host.agent.LIVE_RETRY_DELAY", 0.01)

    def response(request):
        requests.append(request)
        if len(requests) == 2:
            raise httpx.ReadTimeout("lost turn acknowledgement", request=request)
        return httpx.Response(200, json={"verdict": None})

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(response), base_url="https://testserver"
        ) as client:
            publish = Agent(client, tmp_path / "event")._live_show("job")
            await publish("intro", {"A": "red", "B": "blue"})
            await publish("turn", {"state": {"turn": 1}})
            await publish("turn", {"state": {"turn": 2}})

    asyncio.run(scenario())
    assert requests[1].content == requests[2].content
    assert requests[1].extensions["timeout"]["read"] == 8.0
    assert [json.loads(r.content)["index"] for r in requests] == [0, 1, 1, 2]


def test_a_restart_before_reporting_sends_the_saved_result(tmp_path):
    setup = Setup(tmp_path)

    async def scenario():
        setup.enter("red", "charger")
        job = await setup.agent._next_job()

        async def killed(_path):
            raise KeyboardInterrupt

        setup.agent._deliver = killed
        with pytest.raises(KeyboardInterrupt):
            await setup.agent._do(job)
        assert setup.states()[0][1] == "running"
        setup.new_agent()
        await setup.work()

    asyncio.run(scenario())
    assert [s[1] for s in setup.states()] == ["done"]
    assert len(Event.open(setup.root).state.teams["red"].submissions) == 1


def test_a_job_that_finished_unrecorded_is_not_run_twice(tmp_path):
    """Killed after the event changed but before the result was even saved."""
    setup = Setup(tmp_path)

    async def scenario():
        for name in ("red", "blue"):
            setup.enter(name, TEAMS[name])
        await setup.work()
        event = Event.open(setup.root)
        event.lock()
        await event.round_one()
        await event.bracket()
        for kind in ("lock", "round_one", "bracket"):
            setup.arena.request(kind)
            await setup.work()

    asyncio.run(scenario())
    assert {s[1] for s in setup.states()} == {"done"}, setup.states()
    assert Event.open(setup.root).state.checkpoints == []


def test_a_copied_or_broken_zip_is_rejected_without_naming_the_other_team(tmp_path):
    setup = Setup(tmp_path, "docker")  # ZIP ownership is only known with the Docker backend
    event = Event.open(setup.root)
    upload = setup.enter("red", "charger")
    from gladaitor_runner.event import Team

    record = {"kind": "zip", "id": f"sha256:{upload.sha256}", "number": 1}
    event.state.teams["other"] = Team("other", [record])
    event._save()

    async def scenario():
        await setup.work()

    asyncio.run(scenario())
    assert upload.status == "rejected"
    assert upload.reason == "this ZIP is identical to one from another team"


def test_a_leftover_lock_is_reported_and_never_removed_alone(tmp_path):
    setup = Setup(tmp_path)
    (setup.root / ".lock").write_text("123 yesterday", encoding="utf-8")

    async def scenario():
        setup.enter("red", "charger")
        running = asyncio.create_task(setup.agent.run())
        while setup.arena.host.problem is None:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        assert (setup.root / ".lock").exists()
        assert setup.states()[0][1] == "waiting"
        setup.arena.request("clear_lock")
        while any(j.state in ("waiting", "running") for j in setup.arena.state.jobs):
            await asyncio.sleep(0.01)
        setup.agent.stop()
        await running

    asyncio.run(asyncio.wait_for(scenario(), 120))
    assert {s[1] for s in setup.states()} == {"done"}


def test_a_broken_machine_reports_the_job_and_goes_on(tmp_path):
    setup = Setup(tmp_path)

    async def scenario():
        upload = setup.enter("red", "charger")
        setup.arena._stored(upload.id).write_bytes(b"damaged on disk")
        await setup.work()

    asyncio.run(scenario())
    [(kind, state, error)] = setup.states()
    assert (kind, state) == ("submit", "failed")
    assert "checksum" in error


def test_the_agent_stops_when_a_container_may_still_run(tmp_path, monkeypatch):
    setup = Setup(tmp_path)

    async def stuck(*_args):
        raise MatchError([Failure("cleanup", "DockerCleanupError", "still there", "A")])

    monkeypatch.setattr("gladaitor_host.agent.perform", stuck)
    setup.enter("red", "charger")
    with pytest.raises(AgentStoppedError, match="check Docker"):
        asyncio.run(setup.agent.run())
    assert setup.states()[0][1] == "failed"


def test_a_wrong_token_stops_the_agent(tmp_path):
    setup = Setup(tmp_path, token="wrong")
    with pytest.raises(AgentStoppedError, match="GLADAITOR_HOST_TOKEN"):
        asyncio.run(setup.agent.run())


def test_the_token_is_never_sent_unencrypted():
    assert check_server("https://arena.example")
    assert check_server("http://localhost:8000")
    for url in ("http://arena.example", "ftp://localhost", "arena.example"):
        with pytest.raises(ValueError, match="https"):
            check_server(url)


def test_an_event_without_docker_needs_the_unsafe_flag(tmp_path):
    options = argparse.Namespace(
        event=tmp_path / "cup",
        seed=1,
        house=[EXAMPLES / "idle"],
        practice_games=1,
        checkpoint_repetitions=1,
        opponents=6,
        qualifiers=8,
        unsafe_local=True,
    )
    assert open_event(options).config.backend == "local"
    options.unsafe_local = False
    with pytest.raises(EventError, match="without Docker"):
        open_event(options)


def test_bot_health_is_counted_from_the_replay():
    found = describe(ROOT / "tests" / "engine" / "golden" / "hostile-bots.json.gz")
    assert set(found["stats"]) == {"A", "B"}
    assert sum(found["stats"]["A"].values()) + sum(found["stats"]["B"].values()) > 0
    assert json.dumps(found["weapons"])
