"""The stage: what the hall sees, and that nothing is public before it has been shown."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.server.test_server import Site, finished_event, table

from gladaitor_server.stage import BEAT, HOLD, INTRO, RESULT, Director

TURNS = 100
LENGTH = TURNS * BEAT + HOLD


class Hall(Site):
    """A site whose stage follows a clock the test moves."""

    def __init__(self, tmp_path):
        self.now = 1000.0
        super().__init__(tmp_path)

    def start(self):
        super().start()
        self.director = self.app.state.director
        self.director._clock = lambda: self.now
        self.tv = self.screen()

    def wait(self, seconds):
        self.now += seconds
        self.director.tick()

    def stage(self):
        answer = self.tv.get("/api/stage")
        assert answer.is_success
        return answer.json()

    def run_of(self, kind):
        """The matches of a run that have a replay, each made a hundred turns long."""
        matches = [m for m in self.arena.latest(kind)["matches"] if m.get("replay")]
        for match in matches:
            match["result"]["turn"] = TURNS
        return matches

    def replays(self, match):
        url = f"/api/matches/{match}/replay"
        return [b.get(url).status_code == 200 for b in (self.public, self.tv)]


@pytest.fixture
def hall(tmp_path):
    return Hall(tmp_path)


@pytest.fixture
def practice(hall):
    """Two private practice matches between red and blue."""
    hall.upload(hall.team("red"))
    hall.team("blue")
    hall.run_submit()
    hall.run_games("practice", ("red", "blue"), ("blue", "red"))
    return [m["id"] for m in hall.run_of("practice")]


@pytest.fixture
def finale(hall):
    """Everything is played and nothing is revealed. The bracket games, in order."""
    finished_event(hall)
    for match in hall.arena.latest("bracket")["matches"]:
        if match.get("replay"):
            folder = hall.arena.root / "replays" / hall.arena.latest("bracket")["job"]
            folder.mkdir(parents=True, exist_ok=True)
            (folder / match["replay"]).write_bytes(b"\x1f\x8b")
    hall.run_of("final")
    return [m["id"] for m in hall.run_of("bracket")]


def test_the_beat_is_the_viewers():
    viewer = Path(__file__).parents[2] / "web" / "src" / "viewer" / "index.ts"
    found = re.search(r"BEAT_MS\s*=\s*(\d+)", viewer.read_text(encoding="utf-8"))
    assert found and int(found[1]) == round(BEAT * 1000)


def test_a_match_runs_by_itself_and_is_public_only_once_it_ended(hall, practice):
    match = practice[0]
    assert hall.replays(match) == [False, False]
    assert hall.order("play", match=match).is_success
    assert hall.replays(match) == [False, True]
    assert (hall.stage()["scene"], hall.stage()["ends_in"]) == ("intro", INTRO)
    hall.wait(INTRO)
    hall.wait(30 * BEAT)
    page = hall.stage()
    assert (page["scene"], page["turns"]) == ("match", TURNS)
    assert page["turn"] == pytest.approx(30)
    assert hall.replays(match) == [False, True]
    hall.wait(LENGTH - 30 * BEAT)
    assert hall.stage()["scene"] == "result"
    assert hall.replays(match) == [True, True]
    hall.wait(RESULT)
    page = hall.stage()
    assert (page["scene"], page["match"]["id"]) == ("idle", match)  # now it loops
    hall.wait(LENGTH * 3 + 10 * BEAT)
    assert hall.stage()["turn"] == pytest.approx(10)


def test_pause_speed_and_restart_keep_the_right_turn(hall, practice):
    hall.order("play", match=practice[0])
    hall.wait(INTRO)
    hall.wait(10 * BEAT)
    hall.order("speed", speed=2)
    hall.wait(10 * BEAT)
    assert hall.stage()["turn"] == pytest.approx(30)
    hall.order("pause")
    hall.wait(1000)
    page = hall.stage()
    assert (page["turn"], page["ends_in"], page["playing"]) == (pytest.approx(30), None, False)
    hall.order("resume")
    hall.order("resume")
    hall.wait(5 * BEAT)
    assert hall.stage()["turn"] == pytest.approx(40)
    hall.order("restart")
    assert (hall.stage()["scene"], hall.stage()["turn"]) == ("match", 0)
    assert hall.stage()["ends_in"] == pytest.approx(LENGTH / 2)
    for speed in (0, -1, 100, "nan"):
        assert hall.order("speed", speed=speed).status_code == 422


def test_a_server_restart_in_mid_match_resumes_at_the_right_turn(hall, practice):
    hall.order("play", match=practice[0])
    hall.order("add", match=practice[1])
    hall.wait(INTRO)
    hall.wait(20 * BEAT)
    hall.start()
    hall.run_of("practice")
    hall.now += 10 * BEAT  # the screens kept playing
    assert hall.stage()["turn"] == pytest.approx(30)
    hall.now += 24 * 3600  # off overnight: only the match that was on has ended
    assert hall.stage()["scene"] == "result"
    assert hall.replays(practice[1]) == [False, True]


def test_the_playlist_plays_on_and_can_be_changed(hall, practice):
    first, second = practice
    assert hall.order("skip").status_code == 409  # nothing to skip to
    for match in practice:
        assert hall.order("add", match=match).is_success
    assert hall.order("add", match=first).status_code == 409
    assert hall.stage()["next"]["id"] == first
    assert "playlist" not in hall.stage()
    hall.order("skip")
    assert (hall.stage()["match"]["id"], hall.stage()["next"]["id"]) == (first, second)
    hall.order("skip")
    assert hall.stage()["scene"] == "result"
    hall.wait(RESULT)
    assert (hall.stage()["scene"], hall.stage()["match"]["id"]) == ("intro", second)
    hall.order("add", match=first)
    assert [m["id"] for m in hall.order("remove", match=first).json()["playlist"]] == []
    assert hall.order("remove", match=first).status_code == 404
    assert hall.order("play", match="nope").status_code == 404
    for action in ("pause", "resume", "restart"):
        hall.order("show", scene="idle")
        assert hall.order(action).status_code == 409


def test_leaving_a_match_does_not_release_it(hall, practice):
    hall.order("play", match=practice[0])
    hall.wait(INTRO)
    hall.order("show", scene="standings")
    hall.wait(10_000)
    assert hall.stage()["scene"] == "standings"
    assert hall.replays(practice[0]) == [False, False]


def test_reveal_next_runs_the_whole_closing_show(hall, finale):
    team = hall.browser()
    code = hall.arena.team("two").code
    assert team.post("/api/session/team", json={"team": "two", "code": code}).is_success
    seen = []
    for step in range(1, 5 + len(finale) + 1):
        reveal = hall.admin.get("/api/admin").json()["reveal"]
        assert (reveal["done"], reveal["total"]) == (step - 1, 12)
        seen.append(reveal["next"])
        assert hall.order("reveal", step=step).is_success
        assert hall.order("reveal", step=step).status_code == 409  # pressed twice
        if step <= 5:
            assert hall.stage()["scene"] == "standings"
            continue
        games = finale[: step - 5]
        for scene in ("intro", "match"):
            assert hall.stage()["scene"] == scene
            assert hall.stage()["match"]["id"] == games[-1]
            before = hall.public.get("/api/standings").json()["bracket"]
            assert sum(len(s["games"]) for s in before["series"].values()) == len(games) - 1
            for browser in (hall.public, team):
                assert browser.get(f"/api/matches/{games[-1]}").status_code == 404
            hall.wait(INTRO if scene == "intro" else LENGTH)
        assert hall.stage()["scene"] == "result"
        assert hall.public.get(f"/api/matches/{games[-1]}").is_success
        for later in finale[step - 5 :]:
            assert hall.replays(later)[0] is False
        hall.wait(RESULT)
        assert hall.stage()["scene"] == ("champion" if step == 12 else "bracket")
    assert seen[0] == "Show place 5 and below" and seen[4] == "Show place 1"
    assert seen[5] == "Play the next game of semi-final 1"
    assert hall.admin.get("/api/admin").json()["reveal"]["next"] is None
    assert hall.order("reveal", step=13).status_code == 409


def test_bracket_games_cannot_be_shown_out_of_order(hall, finale):
    for match in finale:
        assert hall.order("play", match=match).status_code == 409
        assert hall.order("add", match=match).status_code == 409
    for scene in ("bracket", "champion"):
        assert hall.order("show", scene=scene).status_code == 409
    hall.arena.state.revealed = 5
    assert hall.order("play", match=finale[1]).status_code == 409
    assert hall.order("play", match=finale[0]).is_success
    hall.order("skip")
    assert hall.arena.state.revealed == 6
    hall.order("restart")  # showing it again reveals nothing more
    hall.order("skip")
    assert hall.arena.state.revealed == 6


def test_a_screen_can_only_load_what_is_on_or_next(hall, finale):
    secret = [m["id"] for m in hall.admin.get("/api/admin/matches").json()]
    assert not any(hall.replays(match)[1] for match in secret)
    hall.arena.state.revealed = 5
    assert [m for m in finale if hall.replays(m)[1]] == finale[:1]


def test_a_disqualified_team_leaves_the_stage(hall, finale):
    hall.arena.state.revealed = 5
    hall.order("reveal", step=6)
    hall.admin.post("/api/admin/teams/four/disqualify", json={"disqualified": True})
    assert hall.stage()["scene"] == "bracket"
    assert hall.arena.state.revealed == 6
    assert hall.order("reveal", step=7).is_success  # its next game is counted, not played
    assert hall.stage()["scene"] == "bracket"
    assert "four" not in json.dumps([hall.stage(), hall.public.get("/api/standings").json()])
    bracket = hall.public.get("/api/standings").json()["bracket"]
    assert bracket["series"]["semi-1"]["winner"] == "one"


def test_a_disqualified_team_leaves_the_playlist_and_the_loop(hall, practice):
    hall.order("play", match=practice[0])
    hall.order("skip")
    hall.order("add", match=practice[1])
    hall.admin.post("/api/admin/teams/red/disqualify", json={"disqualified": True})
    page = hall.stage()
    assert (page["scene"], page["match"]) == ("idle", None)
    assert hall.replays(practice[0]) == [False, False]


def test_an_idle_stage_loops_the_checkpoint(hall):
    assert hall.stage()["match"] is None
    for name in ("red", "blue"):
        hall.upload(hall.team(name), name)
        hall.run_submit()
    hall.control("checkpoint")
    hall.run_games("checkpoint", ("red", "blue"), ("blue", "red"), standings=table("red", "blue"))
    first, second = (m["id"] for m in hall.run_of("checkpoint"))
    hall.arena.state.stage.since = hall.now
    assert hall.stage()["match"]["id"] == first
    hall.wait(LENGTH + BEAT)
    page = hall.stage()
    assert (page["match"]["id"], page["turn"]) == (second, pytest.approx(1))
    assert page["ends_in"] == pytest.approx(LENGTH - BEAT)
    hall.wait(LENGTH)
    assert hall.stage()["match"]["id"] == first


def test_the_show_moves_on_with_nobody_watching_and_survives_an_error(hall, practice, caplog):
    hall.order("play", match=practice[0])
    hall.now += INTRO
    with TestClient(hall.app):  # runs the server's background work
        for _ in range(100):
            if hall.arena.state.stage.scene == "match":
                break
            asyncio.run(asyncio.sleep(0.02))
    assert hall.arena.state.stage.scene == "match"

    async def broken():
        director = Director(hall.arena)
        director.tick = lambda: 1 / 0
        task = asyncio.create_task(director.run())
        await asyncio.sleep(0.05)
        assert not task.done()
        task.cancel()

    asyncio.run(broken())
    assert "could not move on" in caplog.text
