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
    assert page["checkpoint"] and page["round_one"] is page["bracket"] is None
    assert any(not m["has_replay"] for m in arena.team_page("Maximus")["matches"])
    # Loading it again must give the same event, as after a server restart.
    assert Arena(arena.root, Hub()).standings_page() == page


def test_a_finished_event_can_be_shown_at_any_step(arena):
    DEMO["Demo"](arena).fill(0)
    first = arena.standings_page()["round_one"]
    assert (first["played"], first["total"]) == (0, 24)
    assert {row["rank"] for row in first["standings"]} == {1}
    arena.state.revealed = 25
    page = arena.standings_page()
    assert page["round_one"]["played"] == 24
    assert page["bracket"]["champion"] is None
    arena.state.revealed = arena.reveal_page()["total"]
    series = arena.standings_page()["bracket"]["series"]
    assert [s["id"] for s in series][-3:] == ["semi-1", "semi-2", "final"] and len(series) == 7
    assert arena.standings_page()["bracket"]["champion"]
    semi = next(s for s in series if s["id"] == "semi-2")
    assert any(m["result"]["reason"] == "tie" for m in semi["games"])


def test_the_demo_can_wait_for_a_decision(arena):
    DEMO["Demo"](arena).fill(None, no_shows=2)
    waiting = arena.admin_page()["undecided"]
    assert [m["awarded"] for m in waiting] == ["A", "A"]
    for match in waiting:
        arena.rule(match["id"], "win")
    assert arena.refusal("bracket") is None
    arena.state.revealed = 24
    public = arena.standings_page()["round_one"]["standings"]
    assert public == arena.latest("round_one")["standings"]


def test_the_demo_table_is_the_one_the_public_gets(arena):
    """The server counts shown matches itself: the match machine's table must agree."""
    DEMO["Demo"](arena).fill(24)
    public = arena.standings_page()["round_one"]["standings"]
    assert public == arena.latest("round_one")["standings"]
