"""The demo data must keep working: the web pages are built against it."""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest

from gladaitor_server.arena import Arena
from gladaitor_server.live import Hub

DEMO = runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "demo.py"))


@pytest.fixture
def arena(tmp_path):
    return Arena(tmp_path, Hub())


def test_an_open_event_has_uploads_in_every_state(arena):
    DEMO["Demo"](arena).fill(None)
    uploads = arena.state.uploads.values()
    assert {u.status for u in uploads} == {"received", "accepted", "rejected"}
    practice = {j.state for j in arena.state.jobs if j.kind == "practice"}
    assert practice == {"waiting", "running", "done"}
    page = arena.standings_page()
    assert page["checkpoint"] and page["final"] is page["bracket"] is None
    assert any(not m["has_replay"] for m in arena.team_page("Maximus")["matches"])
    # Loading it again must give the same event, as after a server restart.
    assert Arena(arena.root, Hub()).standings_page() == page


def test_a_finished_event_can_be_shown_at_any_step(arena):
    DEMO["Demo"](arena).fill(0)
    assert arena.standings_page()["final"] is None
    arena.state.revealed = 5
    assert arena.standings_page()["bracket"]["champion"] is None
    arena.state.revealed = 99
    bracket = arena.standings_page()["bracket"]
    assert bracket["champion"]
    assert any(m["result"]["reason"] == "tie" for m in bracket["series"]["semi-2"]["games"])
