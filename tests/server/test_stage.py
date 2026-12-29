"""The stage: what the hall sees, and that nothing is public before it has been shown."""

from __future__ import annotations

import asyncio
import gzip
import json
import math
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.server.test_server import DRAW, Site, disqualify, finished_event, table

from gladaitor_server.stage import AHEAD, BEAT, BREAK, HOLD, INTRO, RESULT, Director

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
    """Everything is played and nothing is shown. The bracket games with a replay, in order."""
    finished_event(hall)
    for kind in ("round_one", "bracket"):
        folder = hall.arena.root / "replays" / hall.arena.latest(kind)["job"]
        folder.mkdir(parents=True, exist_ok=True)
        for match in hall.run_of(kind):
            (folder / match["replay"]).write_bytes(b"\x1f\x8b")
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


def test_the_whole_tournament_is_shown_match_by_match(hall, finale):
    team = hall.browser()
    code = hall.arena.team("two").code
    assert team.post("/api/session/team", json={"team": "two", "code": code}).is_success
    first = [m["id"] for m in hall.run_of("round_one")]
    due = [*first, None, *finale]
    seen = []
    for number, match in enumerate(due):
        reveal = hall.admin.get("/api/admin").json()["reveal"]
        seen.append((reveal["round"], reveal["next"]))
        step = reveal["done"] + 1
        assert hall.order("reveal", step=step).is_success
        assert hall.order("reveal", step=step).status_code == 409  # pressed twice
        if match is None:
            assert hall.stage()["scene"] == "bracket"
            continue
        for scene in ("intro", "match"):
            assert (hall.stage()["scene"], hall.stage()["match"]["id"]) == (scene, match)
            assert hall.stage()["match"]["number"] == (
                number + 1 + (number > 1) if match in first else None
            )
            for browser in (hall.public, team):
                assert browser.get(f"/api/matches/{match}").status_code == 404
            hall.wait(INTRO if scene == "intro" else LENGTH)
        assert hall.stage()["scene"] == "result"
        assert hall.public.get(f"/api/matches/{match}").is_success
        for later in filter(None, due[number + 1 :]):
            assert hall.replays(later)[0] is False
        hall.wait(RESULT)
        after = "standings" if match in first else "bracket"
        assert hall.stage()["scene"] == ("champion" if match == due[-1] else after)
    assert seen[0] == (1, "match 1, one against two")
    assert seen[2] == (1, "match 4, two against three")  # the third was aborted
    assert seen[4] == (3, "the draw")
    assert seen[5] == (3, "one against four")
    reveal = hall.admin.get("/api/admin").json()["reveal"]
    assert (reveal["next"], reveal["refusal"]) == (None, "everything is revealed")
    assert hall.order("reveal", step=reveal["done"] + 1).status_code == 409


def test_a_round_plays_on_by_itself_and_stops_at_its_end(hall, finale):
    hall.order("reveal", step=1, auto=True)
    shown = []
    for _ in range(4):
        shown.append(hall.stage()["match"]["id"])
        page = hall.admin.get("/api/stage").json()
        assert page["auto"] is True
        assert (page["round"]["number"], page["round"]["matches"]) == (1, 5 - len(shown))
        each = INTRO + LENGTH + RESULT + BREAK
        assert page["round"]["seconds"] == round((5 - len(shown)) * each)
        for seconds in (INTRO, LENGTH, RESULT):
            hall.wait(seconds)
        assert hall.stage()["scene"] == "standings"
        assert hall.stage()["ends_in"] == BREAK
        hall.wait(BREAK)
    assert shown == [m["id"] for m in hall.run_of("round_one")]
    hall.wait(10_000)
    page = hall.admin.get("/api/stage").json()
    assert (page["scene"], page["auto"], page["ends_in"]) == ("standings", False, None)
    assert page["round"]["number"] == 3 and page["round"]["matches"] == len(finale)
    assert "auto" not in hall.stage() and "round" not in hall.stage()


def test_a_round_can_be_stopped_after_the_match_on_stage(hall, finale):
    hall.order("reveal", step=1, auto=True)
    assert hall.order("stop_auto").json()["auto"] is False
    for seconds in (INTRO, LENGTH, RESULT):
        hall.wait(seconds)
    hall.wait(10_000)
    assert hall.stage()["scene"] == "standings"
    assert hall.arena.state.revealed == 1

    hall.order("reveal", step=2, auto=True)
    hall.order("skip")
    hall.order("skip")
    assert hall.stage()["scene"] == "standings"
    hall.order("skip")  # no need to wait for the next one
    assert hall.stage()["scene"] == "intro"
    hall.order("show", scene="idle")
    assert hall.admin.get("/api/stage").json()["auto"] is False


def test_the_playlist_waits_while_a_round_plays(hall, finale):
    shown = hall.run_of("round_one")[0]["id"]
    hall.order("reveal", step=1)
    hall.order("skip")
    hall.order("add", match=shown)
    hall.order("reveal", step=2, auto=True)
    second = hall.stage()["match"]["id"]
    for _ in range(3):
        hall.order("skip")
    assert hall.stage()["match"]["id"] not in (shown, second)


def test_tournament_matches_cannot_be_shown_out_of_order(hall, finale):
    for match in [m["id"] for m in hall.run_of("round_one")] + finale:
        assert hall.order("play", match=match).status_code == 409
        assert hall.order("add", match=match).status_code == 409
    for scene in ("bracket", "champion"):
        assert hall.order("show", scene=scene).status_code == 409
    hall.order("reveal", step=1)
    hall.order("skip")
    assert hall.arena.state.revealed == 1
    hall.order("restart")  # showing it again reveals nothing more
    hall.order("skip")
    assert hall.arena.state.revealed == 1
    assert hall.order("play", match=hall.run_of("round_one")[0]["id"]).is_success


def test_a_screen_can_only_load_what_is_on_or_next(hall, finale):
    secret = [m["id"] for m in hall.admin.get("/api/admin/matches").json()]
    first = hall.run_of("round_one")[0]["id"]
    assert [m for m in secret if hall.replays(m)[1]] == [first]
    hall.arena.state.revealed = DRAW + 1
    assert [m for m in finale if hall.replays(m)[1]] == finale[:1]


def test_a_disqualified_loser_leaves_the_stage_and_the_show_goes_on(hall, finale):
    hall.arena.state.revealed = DRAW + 1
    hall.order("reveal", step=DRAW + 2, auto=True)
    disqualify(hall, "four")
    assert hall.stage()["scene"] == "bracket"
    assert "four" not in json.dumps([hall.stage(), hall.public.get("/api/standings").json()])
    hall.wait(BREAK)
    assert hall.stage()["match"]["id"] == finale[2]
    hall.order("skip")
    bracket = hall.public.get("/api/standings").json()["bracket"]
    assert bracket["series"][0]["winner"] == "one"


def test_nothing_is_left_to_show_when_only_a_disqualified_team_remains(hall, finale):
    hall.arena.state.revealed = 3
    disqualify(hall, "two")
    disqualify(hall, "five")
    assert hall.arena.reveal_page()["next"] == "the draw"
    assert hall.order("reveal", step=4).is_success
    assert hall.stage()["scene"] == "bracket"


def test_a_disqualified_winner_stops_the_show_until_the_bracket_is_played_again(hall, finale):
    hall.arena.state.revealed = DRAW + 1
    hall.order("reveal", step=DRAW + 2, auto=True)
    disqualify(hall, "one")
    assert hall.stage()["scene"] == "bracket"
    hall.wait(BREAK)
    assert hall.admin.get("/api/stage").json()["auto"] is False
    answer = hall.order("reveal", step=DRAW + 2)
    assert answer.status_code == 409 and "play the bracket again" in answer.json()["error"]


def test_a_disqualified_team_leaves_the_playlist_and_the_loop(hall, practice):
    hall.order("play", match=practice[0])
    hall.order("skip")
    hall.order("add", match=practice[1])
    hall.admin.post("/api/admin/teams/red/disqualify", json={"disqualified": True})
    page = hall.stage()
    assert (page["scene"], page["match"]) == ("idle", None)
    assert hall.replays(practice[0]) == [False, False]


def test_anyone_can_follow_a_match_turn_by_turn_but_not_ahead(hall, finale):
    hall.arena.state.revealed = DRAW + 1
    match = hall.stage()["next"]["id"]  # a bracket game: what follows it is a secret too
    run, stored = hall.arena.find(match)
    replay = {"schema_version": 1, "loadouts": {}, "initial_state": {}, "meta": {"golden": "x"}}
    replay |= {"turns": [{"turn": n + 1} for n in range(TURNS)], "result": stored["result"]}
    path = hall.arena.root / "replays" / run["job"] / stored["replay"]
    path.write_bytes(gzip.compress(json.dumps(replay).encode()))
    early = math.ceil(AHEAD / BEAT)

    def turns(after=0):
        return hall.public.get("/api/stage/turns", params={"match": match, "after": after})

    assert hall.public.get("/api/stage").json()["next"] is None
    assert turns().status_code == 404  # not on stage yet
    assert hall.order("reveal", step=DRAW + 2, auto=True).is_success
    first = turns().json()
    assert first["start"] == {"schema_version": 1, "loadouts": {}, "initial_state": {}}
    assert len(first["turns"]) == early
    hall.wait(INTRO)
    hall.wait(30 * BEAT)
    more = turns(early).json()
    assert more == {"turns": [{"turn": n + 1} for n in range(early, 30 + early)]}
    assert turns(TURNS).json() == {"turns": []}
    assert turns(-1).status_code == 422

    page = hall.public.get("/api/stage").json()
    assert (page["scene"], page["streamed"], page["next"]) == ("match", True, None)
    assert page["turn"] == pytest.approx(30)
    assert page["match"]["result"] is None
    assert not {"playlist", "auto", "round"} & page.keys()
    assert hall.stage()["streamed"] is False
    assert hall.replays(match) == [False, True]
    hall.wait(LENGTH)
    assert turns().status_code == 404
    assert hall.public.get("/api/stage").json()["match"]["result"] == stored["result"]
    assert hall.replays(match)[0] is True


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
