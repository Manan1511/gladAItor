"""End-to-end live event using the real Docker worker and a PostgreSQL server."""

from __future__ import annotations

import asyncio
import io
import os
import uuid
import zipfile
from pathlib import Path

import httpx
import psycopg
import pytest

from gladaitor_host.agent import Agent
from gladaitor_runner.event import Event, EventConfig
from gladaitor_server.app import COOKIE, create_app
from gladaitor_server.postgres import PostgresSessions, PostgresStore
from gladaitor_server.settings import Settings

DATABASE_URL = os.environ.get("GLADAITOR_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL or os.environ.get("GLADAITOR_DOCKER_TESTS") != "1",
    reason="requires PostgreSQL and the Docker worker image",
)
ROOT = Path(__file__).resolve().parents[2]
TOKEN = "t" * 40


def bot_zip(name: str) -> bytes:
    """Package one of the repository's bots as a participant upload."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("main.py", (ROOT / "bots" / name / "main.py").read_bytes())
    return output.getvalue()


def test_neon_submission_to_docker_live_round(tmp_path, monkeypatch):
    store = PostgresStore(DATABASE_URL)
    store.initialize()
    event_id = "test-" + uuid.uuid4().hex
    settings = Settings(tmp_path / "server", "correct horse battery", TOKEN, secure_cookies=False)
    first = create_app(settings, shared_store=store, event_id=event_id)
    second = create_app(settings, shared_store=store, event_id=event_id)
    event_root = tmp_path / "event"
    Event.create(
        event_root,
        EventConfig("test", 7, "docker", practice_games=1, checkpoint_repetitions=1),
        [ROOT / "runner" / "examples" / "idle"],
    )
    monkeypatch.setattr("gladaitor_host.agent.LIVE_DELAYS", {"turn": 0.02})
    monkeypatch.setattr("gladaitor_host.agent.LIVE_FINAL_TURN", 0.02)
    tokens: list[str] = []

    async def scenario():
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=first), base_url="http://test"
            ) as admin,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=second), base_url="http://test"
            ) as public,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=first),
                base_url="http://test",
                headers={"Authorization": f"Bearer {TOKEN}"},
            ) as host,
        ):
            assert (
                await admin.post("/api/session/admin", json={"password": "correct horse battery"})
            ).status_code == 200
            tokens.append(admin.cookies[COOKIE])
            for team, bot in (("red", "simple"), ("blue", "careful")):
                created = await admin.post("/api/admin/teams", json={"name": team})
                assert created.status_code == 201
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=second), base_url="http://test"
                ) as participant:
                    signed = await participant.post(
                        "/api/session/team", json={"team": team, "code": created.json()["code"]}
                    )
                    assert signed.status_code == 200
                    tokens.append(participant.cookies[COOKIE])
                    assert (
                        await participant.post("/api/team/uploads", content=bot_zip(bot))
                    ).status_code == 201

            async def run_jobs(watch_live=False):
                agent = Agent(host, event_root, retry_delay=0.05)
                saw_turn = False

                async def watch():
                    nonlocal saw_turn
                    while True:
                        page = (await admin.get("/api/admin")).json()
                        states = [job["state"] for job in page["jobs"]]
                        assert "failed" not in states, page["jobs"]
                        if watch_live:
                            stage = (await public.get("/api/stage")).json()
                            if stage.get("live") and stage["scene"] == "match":
                                assert stage["match"]["result"] is None
                                turns = await public.get(
                                    "/api/stage/turns",
                                    params={"match": stage["match"]["id"], "after": 0},
                                )
                                if turns.status_code == 200 and turns.json()["turns"]:
                                    saw_turn = True
                        if not any(state in ("running", "waiting") for state in states):
                            agent.stop()
                            return
                        await asyncio.sleep(0.05)

                watcher = asyncio.create_task(watch())
                try:
                    await asyncio.wait_for(asyncio.gather(agent.run(), watcher), 300)
                finally:
                    watcher.cancel()
                if watch_live:
                    assert saw_turn

            await run_jobs()
            assert (await admin.post("/api/admin/jobs", json={"kind": "lock"})).status_code == 201
            await run_jobs()
            assert (
                await admin.post("/api/admin/jobs", json={"kind": "round_one", "live": True})
            ).status_code == 201
            await run_jobs(watch_live=True)
            assert (await public.get("/api/standings")).json()["round_one"]["played"] == 1

    try:
        asyncio.run(scenario())
    finally:
        sessions = PostgresSessions(DATABASE_URL, event_id)
        for token in tokens:
            sessions.end(token)
        with psycopg.connect(DATABASE_URL) as connection:
            connection.execute("DELETE FROM gladaitor_objects WHERE event_id = %s", (event_id,))
            connection.execute("DELETE FROM gladaitor_events WHERE event_id = %s", (event_id,))
