"""Integration checks for the shared PostgreSQL event store.

Set GLADAITOR_TEST_DATABASE_URL to a disposable PostgreSQL database to run these.
All test event changes are rolled back.
"""

import os
import threading
import uuid

import pytest

from gladaitor_server.postgres import PostgresStore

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
