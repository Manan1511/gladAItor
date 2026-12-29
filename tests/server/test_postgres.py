"""Integration checks for the shared PostgreSQL event store.

Set GLADAITOR_TEST_DATABASE_URL to a disposable PostgreSQL database to run these.
All test event changes are rolled back.
"""

import os
import threading
import uuid

import pytest
from fastapi.testclient import TestClient

from gladaitor_server.access import PUBLIC, Viewer
from gladaitor_server.app import COOKIE, create_app
from gladaitor_server.arena import Arena
from gladaitor_server.live import Hub
from gladaitor_server.postgres import PostgresEventFiles, PostgresSessions, PostgresStore
from gladaitor_server.settings import Settings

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
