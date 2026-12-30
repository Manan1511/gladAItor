"""Integration checks for the shared PostgreSQL event store.

Set GLADAITOR_TEST_DATABASE_URL to a disposable PostgreSQL database to run these.
All test event changes are rolled back.
"""

import asyncio
import gzip
import io
import json
import os
import runpy
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from gladaitor_server.access import PUBLIC, Viewer
from gladaitor_server.app import COOKIE, create_app
from gladaitor_server.arena import Arena, Job
from gladaitor_server.live import Hub
from gladaitor_server.postgres import PostgresEventFiles, PostgresSessions, PostgresStore
from gladaitor_server.settings import Settings
from gladaitor_server.stage import Director

DATABASE_URL = os.environ.get("GLADAITOR_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="requires a PostgreSQL test database")


class RollbackError(Exception):
    """Deliberately abort a test transaction."""


def test_state_and_object_roll_back_together():
    store = PostgresStore(DATABASE_URL)
    store.initialize()
    event = "test-" + uuid.uuid4().hex
    with pytest.raises(RollbackError), store.transaction(event) as tx:
        assert tx.state() == (0, {})
        assert tx.get_object("upload") is None
        tx.put_object("upload", b"\x00test\xff")
        assert tx.save({"teams": ["red"]}) == 1
        assert tx.state() == (1, {"teams": ["red"]})
        assert tx.get_object("upload") == b"\x00test\xff"
        raise RollbackError
    with pytest.raises(RollbackError), store.transaction(event) as tx:
        assert tx.state() == (0, {})
        assert tx.get_object("upload") is None
        raise RollbackError


def test_arena_state_and_objects_use_transaction_storage(tmp_path):
    store = PostgresStore(DATABASE_URL)
    event = "test-" + uuid.uuid4().hex
    with pytest.raises(RollbackError), store.transaction(event) as tx:
        files = PostgresEventFiles(tx)
        arena = Arena(tmp_path, Hub(), storage=files)
        arena.create_team("red")
        files.write("uploads/test.zip", b"test bytes")
        files.flush()
        reopened = Arena(tmp_path, Hub(), storage=PostgresEventFiles(tx))
        assert "red" in reopened.state.teams
        assert reopened.storage.read("uploads/test.zip") == b"test bytes"
        raise RollbackError
    with pytest.raises(RollbackError), store.transaction(event) as tx:
        assert tx.state() == (0, {})
        assert tx.get_object("uploads/test.zip") is None
        raise RollbackError


def test_event_lock_serializes_independent_connections():
    store = PostgresStore(DATABASE_URL)
    event = "test-" + uuid.uuid4().hex
    attempted, acquired = threading.Event(), threading.Event()
    errors = []

    def second():
        try:
            attempted.set()
            with store.transaction(event):
                acquired.set()
                raise RollbackError
        except RollbackError:
            pass
        except Exception as exc:
            errors.append(exc)

    with pytest.raises(RollbackError), store.transaction(event):
        thread = threading.Thread(target=second)
        thread.start()
        assert attempted.wait(5)
        assert not acquired.wait(0.5)
        raise RollbackError
    thread.join(10)
    assert not thread.is_alive()
    assert not errors
    assert acquired.is_set()


def test_sessions_are_shared_across_instances_and_can_be_revoked():
    PostgresStore(DATABASE_URL).initialize()
    first, second = PostgresSessions(DATABASE_URL), PostgresSessions(DATABASE_URL)
    team = "test-" + uuid.uuid4().hex
    token = first.create(Viewer("team", team))
    second_token = second.create(Viewer("team", team))
    try:
        assert second.viewer(token) == Viewer("team", team)
        first.end(token)
        assert second.viewer(token) == PUBLIC
        assert first.viewer(second_token) == Viewer("team", team)
        first.end_team(team)
        assert second.viewer(second_token) == PUBLIC
    finally:
        first.end(token)
        second.end(second_token)


def test_sessions_and_team_revocations_are_isolated_by_event():
    PostgresStore(DATABASE_URL).initialize()
    suffix = uuid.uuid4().hex
    first = PostgresSessions(DATABASE_URL, "test-a-" + suffix)
    second = PostgresSessions(DATABASE_URL, "test-b-" + suffix)
    token_a = first.create(Viewer("team", "same-team"))
    token_b = second.create(Viewer("team", "same-team"))
    try:
        assert second.viewer(token_a) == PUBLIC
        first.end_team("same-team")
        assert first.viewer(token_a) == PUBLIC
        assert second.viewer(token_b) == Viewer("team", "same-team")
    finally:
        first.end(token_a)
        second.end(token_b)


def test_http_session_survives_application_restart(tmp_path):
    PostgresStore(DATABASE_URL).initialize()
    store = PostgresSessions(DATABASE_URL)
    settings = Settings(tmp_path, "correct horse battery", "t" * 40, secure_cookies=False)
    first = TestClient(create_app(settings, session_store=store))
    second = TestClient(create_app(settings, session_store=PostgresSessions(DATABASE_URL)))
    answer = first.post("/api/session/admin", json={"password": "correct horse battery"})
    assert answer.status_code == 200
    token = first.cookies.get(COOKIE)
    try:
        second.cookies.set(COOKIE, token)
        assert second.get("/api/session").json()["role"] == "admin"
        assert second.delete("/api/session").status_code == 200
        assert first.get("/api/session").json()["role"] == "public"
    finally:
        store.end(token)


def test_vercel_entrypoint_serves_site_and_uses_neon(monkeypatch):
    root = Path(__file__).parents[2]
    if not (root / "web" / "dist" / "index.html").is_file():
        pytest.skip("build the frontend before testing the Vercel entry point")
    PostgresStore(DATABASE_URL).initialize()
    event = "test-" + uuid.uuid4().hex
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("GLADAITOR_EVENT_ID", event)
    monkeypatch.setenv("GLADAITOR_ADMIN_PASSWORD", "correct horse battery")
    monkeypatch.setenv("GLADAITOR_HOST_TOKEN", "t" * 40)
    app = runpy.run_path(str(root / "vercel_app.py"))["app"]
    client = TestClient(app, base_url="https://testserver")
    token = None
    try:
        assert client.get("/").status_code == 200
        assert client.get("/tv").status_code == 200
        assert client.get("/atlas/arena.png").status_code == 200
        assert (
            client.post(
                "/api/session/admin", json={"password": "correct horse battery"}
            ).status_code
            == 200
        )
        token = client.cookies.get(COOKIE)
        assert client.post("/api/admin/teams", json={"name": "red"}).status_code == 201
        assert client.get("/api/admin").json()["teams"][0]["name"] == "red"
    finally:
        PostgresSessions(DATABASE_URL, event).end(token)
        with psycopg.connect(DATABASE_URL) as connection:
            connection.execute("DELETE FROM gladaitor_objects WHERE event_id = %s", (event,))
            connection.execute("DELETE FROM gladaitor_events WHERE event_id = %s", (event,))


def test_shared_api_keeps_teams_jobs_and_uploads_across_instances(tmp_path):
    store = PostgresStore(DATABASE_URL)
    store.initialize()
    event = "test-" + uuid.uuid4().hex
    settings = Settings(tmp_path, "correct horse battery", "t" * 40, secure_cookies=False)
    first = TestClient(create_app(settings, shared_store=store, event_id=event))
    second = TestClient(create_app(settings, shared_store=store, event_id=event))
    token = None
    team_token = None
    try:
        answer = first.post("/api/session/admin", json={"password": "correct horse battery"})
        assert answer.status_code == 200
        token = first.cookies.get(COOKIE)
        second.cookies.set(COOKIE, token)
        created = first.post("/api/admin/teams", json={"name": "red"})
        assert created.status_code == 201
        assert second.get("/api/admin").json()["teams"][0]["name"] == "red"
        team = TestClient(create_app(settings, shared_store=store, event_id=event))
        assert (
            team.post(
                "/api/session/team", json={"team": "red", "code": created.json()["code"]}
            ).status_code
            == 200
        )
        team_token = team.cookies.get(COOKIE)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("main.py", "LOADOUT = {'weapon': 'axe'}\n#" + "x" * 1024**2)
        data = buffer.getvalue()
        started = team.post("/api/team/uploads/chunks", json={"size": len(data)})
        assert started.status_code == 201
        base = "/api/team/uploads/chunks/" + started.json()["id"]
        for index, offset in enumerate(range(0, len(data), 1024**2)):
            assert (
                team.put(f"{base}/{index}", content=data[offset : offset + 1024**2]).status_code
                == 200
            )
        upload = team.post(f"{base}/finish")
        assert upload.status_code == 201
        assert team.post(f"{base}/finish").json() == upload.json()
        host = {"Authorization": "Bearer " + "t" * 40}
        submitted = first.post("/api/host/jobs/next", json={}, headers=host).json()["job"]
        assert submitted["kind"] == "submit"
        assert (
            second.get(f"/api/host/uploads/{upload.json()['id']}", headers=host).content
            == buffer.getvalue()
        )
        assert (
            second.post(
                f"/api/host/jobs/{submitted['id']}/result",
                json={"ok": True, "result": {"status": "accepted", "version": 1, "weapon": "axe"}},
                headers=host,
            ).status_code
            == 200
        )
        assert team.get("/api/team").json()["uploads"][0]["status"] == "accepted"
        assert first.post("/api/host/jobs/next", json={}, headers=host).json()["job"] is None
        assert second.post("/api/admin/jobs", json={"kind": "backup"}).status_code == 201
        response = first.post(
            "/api/host/jobs/next", json={}, headers={"Authorization": "Bearer " + "t" * 40}
        )
        assert response.status_code == 200
        assert response.json()["job"]["kind"] == "backup"
        assert second.get("/api/admin").json()["jobs"][0]["state"] == "running"
    finally:
        PostgresSessions(DATABASE_URL, event).end(token)
        PostgresSessions(DATABASE_URL, event).end(team_token)
        with psycopg.connect(DATABASE_URL) as connection:
            connection.execute("DELETE FROM gladaitor_objects WHERE event_id = %s", (event,))
            connection.execute("DELETE FROM gladaitor_events WHERE event_id = %s", (event,))


def test_live_turns_and_result_are_visible_only_when_published(tmp_path):
    store = PostgresStore(DATABASE_URL)
    store.initialize()
    event = "test-" + uuid.uuid4().hex
    settings = Settings(tmp_path, "correct horse battery", "t" * 40, secure_cookies=False)
    first = TestClient(create_app(settings, shared_store=store, event_id=event))
    second = TestClient(create_app(settings, shared_store=store, event_id=event))
    host = {"Authorization": "Bearer " + "t" * 40}
    fight = uuid.uuid4().hex
    source = Path(__file__).parents[1] / "engine" / "golden" / "axe-v-axe.json.gz"
    replay = json.loads(gzip.decompress(source.read_bytes()))
    try:
        with store.transaction(event) as tx:
            files = PostgresEventFiles(tx)
            arena = Arena(tmp_path, Hub(), storage=files)
            arena.create_team("red")
            arena.create_team("blue")
            arena.state.jobs.append(
                Job("livejob", "round_one", "2026-01-01T00:00:00+00:00", state="running", live=True)
            )
            arena.save()
            files.flush()
        url = "/api/host/jobs/livejob/live"

        def publish(index, phase, data):
            return first.post(
                url,
                json={"fight": fight, "index": index, "phase": phase, "data": data},
                headers=host,
            )

        assert publish(0, "intro", {"A": "red", "B": "blue"}).status_code == 200
        assert second.get("/api/stage").json()["match"]["result"] is None
        assert publish(1, "start", replay).status_code == 200
        assert publish(2, "turn", replay["turns"][0]).status_code == 200
        # The other app instance can briefly hold its previous public snapshot.
        time.sleep(0.26)
        with ThreadPoolExecutor() as reader, store.transaction(event):
            # A spectator should get the last committed state even while a writer owns
            # the event lock. The old route would wait for this transaction to end.
            state = reader.submit(second.get, "/api/stage").result(timeout=5).json()
        assert state["live"] and state["match"]["result"] is None
        turns = second.get("/api/stage/turns", params={"match": fight, "after": 0}).json()
        assert turns["turns"] == replay["turns"][:1]
        assert second.get("/api/stage/turns", params={"match": fight, "after": 1}).json() == {
            "turns": []
        }
        assert (
            second.get("/api/stage/turns", params={"match": "wrong", "after": 0}).status_code == 404
        )
        assert publish(3, "result", {"result": replay["result"]}).status_code == 200
        time.sleep(0.26)
        assert second.get("/api/stage").json()["match"]["result"] == replay["result"]
    finally:
        with psycopg.connect(DATABASE_URL) as connection:
            connection.execute("DELETE FROM gladaitor_objects WHERE event_id = %s", (event,))
            connection.execute("DELETE FROM gladaitor_events WHERE event_id = %s", (event,))


@pytest.mark.skipif(os.environ.get("GLADAITOR_LOAD_TEST") != "1", reason="explicit load test only")
def test_live_reads_for_120_concurrent_spectators(tmp_path, monkeypatch):
    store = PostgresStore(DATABASE_URL)
    store.initialize()
    event, fight = "test-" + uuid.uuid4().hex, uuid.uuid4().hex
    settings = Settings(tmp_path, "correct horse battery", "t" * 40, secure_cookies=False)
    app = create_app(settings, shared_store=store, event_id=event)
    source = Path(__file__).parents[1] / "engine" / "golden" / "axe-v-axe.json.gz"
    replay = json.loads(gzip.decompress(source.read_bytes()))
    try:
        with store.transaction(event) as tx:
            files = PostgresEventFiles(tx)
            arena = Arena(tmp_path, Hub(), storage=files)
            arena.state.jobs.append(
                Job("livejob", "round_one", "2026-01-01T00:00:00+00:00", state="running", live=True)
            )
            arena.save()
            director = Director(arena)
            director.live_update("livejob", fight, 0, "intro", {"A": "red", "B": "blue"})
            director.live_update("livejob", fight, 1, "start", replay)
            director.live_update("livejob", fight, 2, "turn", replay["turns"][0])
            files.flush()

        snapshot_reads = 0
        read_snapshot = store.public_live

        def counted_read(event_id):
            nonlocal snapshot_reads
            snapshot_reads += 1
            time.sleep(0.05)  # Overlap spectators while the database read is in flight.
            return read_snapshot(event_id)

        monkeypatch.setattr(store, "public_live", counted_read)

        async def load():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:

                async def watch(spectator):
                    started = time.monotonic()
                    after = spectator % 2
                    status, response = await asyncio.gather(
                        client.get("/api/stage"),
                        client.get("/api/stage/turns", params={"match": fight, "after": after}),
                    )
                    assert status.status_code == 200
                    assert status.json()["match"]["result"] is None
                    assert response.status_code == 200
                    assert response.json()["turns"] == replay["turns"][after:1]
                    return time.monotonic() - started

                return await asyncio.gather(*(watch(n) for n in range(120)))

        durations = sorted(asyncio.run(load()))
        assert snapshot_reads == 1
        print(f"120 concurrent spectators: p95 {durations[113]:.2f}s")
    finally:
        with psycopg.connect(DATABASE_URL) as connection:
            connection.execute("DELETE FROM gladaitor_objects WHERE event_id = %s", (event,))
            connection.execute("DELETE FROM gladaitor_events WHERE event_id = %s", (event,))
