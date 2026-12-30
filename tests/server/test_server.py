"""The web server's rules: who may do what, when, and what they can see."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import io
import json
import zipfile
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from gladaitor_runner.event import TEAM_NAME as RUNNER_TEAM_NAME
from gladaitor_server.access import Limiter, Viewer
from gladaitor_server.app import COOKIE, PAGES, create_app
from gladaitor_server.arena import MAX_UNCHECKED, TEAM_NAME
from gladaitor_server.live import Hub
from gladaitor_server.settings import Settings, SettingsError, from_environment

PASSWORD = "correct horse battery"
TOKEN = "t" * 40
HOST = {"Authorization": f"Bearer {TOKEN}"}


def bot_zip(marker: str = "") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("main.py", f"LOADOUT = {{'weapon': 'axe'}}\n# {marker}\n")
    return buffer.getvalue()


class Site:
    """One server, with a separate browser per user and a hand-driven match machine."""

    def __init__(self, tmp_path, **settings):
        options = {"upload_interval": 0.0, "long_poll": 0.0, "secure_cookies": False}
        self.settings = Settings(tmp_path / "data", PASSWORD, TOKEN, **(options | settings))
        self.start()

    def start(self):
        self.app = create_app(self.settings)
        self.arena = self.app.state.arena
        self.public = self.browser()
        self.admin = self.browser()
        assert self.admin.post("/api/session/admin", json={"password": PASSWORD}).is_success

    def browser(self):
        return TestClient(self.app)

    def team(self, name):
        code = self.admin.post("/api/admin/teams", json={"name": name}).json()["code"]
        browser = self.browser()
        assert browser.post("/api/session/team", json={"team": name, "code": code}).is_success
        return browser

    def screen(self):
        browser = self.browser()
        assert browser.post("/api/session/screen", json={"password": PASSWORD}).is_success
        return browser

    def next_job(self, **hello):
        answer = self.public.post("/api/host/jobs/next", json=hello, headers=HOST)
        assert answer.is_success
        return answer.json()["job"]

    def finish(self, job, result=None, **report):
        report = {"ok": True, "result": result} | report
        url = f"/api/host/jobs/{job['id']}/result"
        return self.public.post(url, json=report, headers=HOST)

    def upload(self, browser, marker=""):
        return browser.post("/api/team/uploads", content=bot_zip(marker))

    def run_submit(self, version=1):
        job = self.next_job()
        assert job["kind"] == "submit"
        self.finish(job, {"status": "accepted", "version": version, "weapon": "axe"})

    def run_games(self, kind, *games, **extra):
        if kind in ("practice", "checkpoint"):
            # Model a legacy run already claimed before this version retired it.
            label = "checkpoint-01" if kind == "checkpoint" else None
            self.arena._queue(kind, label=label).state = "running"
        job = self.next_job()
        assert job["kind"] == kind
        matches = []
        for number, (a, b) in enumerate(games, 1):
            name = f"match-{number:04}.json.gz"
            url = f"/api/host/jobs/{job['id']}/replays/{name}"
            assert self.public.put(url, content=gzip.compress(b"{}"), headers=HOST).is_success
            stats = {"A": {"crash": 1}, "B": {"crash": 2}}
            matches.append({"A": a, "B": b, "replay": name, "stats": stats, "result": {}})
        self.finish(job, {"matches": matches, "ratings": [], **extra})
        return job

    def order(self, action, **details):
        return self.admin.post("/api/admin/stage", json={"action": action, **details})

    def control(self, kind):
        return self.admin.post("/api/admin/jobs", json={"kind": kind})


@pytest.fixture
def site(tmp_path):
    return Site(tmp_path)


def test_chunked_upload_is_private_and_retries_completion(site):
    team = site.team("red")
    other = site.team("blue")
    data = bot_zip("x" * (1024 * 1024))
    pending = team.post("/api/team/uploads/chunks", json={"size": len(data)})
    assert pending.status_code == 201
    upload_id = pending.json()["id"]
    base = f"/api/team/uploads/chunks/{upload_id}"
    assert other.put(f"{base}/0", content=data[: 1024 * 1024]).status_code == 404
    assert team.post(f"{base}/finish").status_code == 409
    for index, start in enumerate(range(0, len(data), 1024 * 1024)):
        assert (
            team.put(f"{base}/{index}", content=data[start : start + 1024 * 1024]).status_code
            == 200
        )
    result = team.post(f"{base}/finish")
    assert result.status_code == 201
    assert team.post(f"{base}/finish").json() == result.json()
    assert site.arena.upload_path(result.json()["id"]).read_bytes() == data


def test_chunked_host_result_is_verified_and_retryable(site):
    assert site.control("backup").status_code == 201
    job = site.next_job()
    base = f"/api/host/jobs/{job['id']}/transfers"
    data = json.dumps({"ok": True, "padding": "x" * (1024 * 1024)}).encode()
    start = site.public.post(
        base,
        json={
            "kind": "result",
            "name": "",
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        },
        headers=HOST,
    )
    assert start.status_code == 200
    transfer = f"{base}/{start.json()['id']}"
    assert site.public.post(f"{transfer}/finish", headers=HOST).status_code == 409
    for index, start in enumerate(range(0, len(data), 1024 * 1024)):
        assert (
            site.public.put(
                f"{transfer}/{index}", content=data[start : start + 1024 * 1024], headers=HOST
            ).status_code
            == 200
        )
    assert site.public.post(f"{transfer}/finish", headers=HOST).status_code == 200
    assert site.public.post(f"{transfer}/finish", headers=HOST).status_code == 200
    assert site.arena.job(job["id"]).state == "done"


def series(name, teams, winner, decided_by="wins"):
    """One series of a bracket, as the match machine reports it."""
    kind = name.split("-")[0]
    done = {"wins": {}, "winner": winner, "decided_by": decided_by}
    return {"id": name, "round": kind, "teams": list(teams), **done}


def table(*teams):
    return [{"team": t, "rank": n, "points": 1} for n, t in enumerate(teams, 1)]


# ---------------------------------------------------------------- access


def test_every_private_endpoint_rejects_the_wrong_user(site):
    team, screen = site.team("red"), site.screen()
    admin_calls = [
        ("GET", "/api/admin"),
        ("GET", "/api/admin/matches"),
        ("POST", "/api/admin/stage"),
        ("GET", "/api/admin/uploads/0000000000000000"),
        ("POST", "/api/admin/teams"),
        ("POST", "/api/admin/teams/red/code"),
        ("POST", "/api/admin/teams/red/disqualify"),
        ("POST", "/api/admin/matches/x/ruling"),
        ("POST", "/api/admin/live/x/ruling"),
        ("POST", "/api/admin/jobs"),
        ("POST", "/api/admin/jobs/x/retry"),
        ("DELETE", "/api/admin/jobs/x"),
    ]
    host_calls = [
        ("POST", "/api/host/jobs/next"),
        ("GET", "/api/host/uploads/0000000000000000"),
        ("POST", "/api/host/jobs/x/progress"),
        ("POST", "/api/host/jobs/x/result"),
        ("POST", "/api/host/jobs/x/live"),
        ("PUT", "/api/host/jobs/x/replays/match-0001.json.gz"),
        ("POST", "/api/host/jobs/x/transfers"),
        ("PUT", "/api/host/jobs/x/transfers/" + "0" * 32 + "/0"),
        ("POST", "/api/host/jobs/x/transfers/" + "0" * 32 + "/finish"),
    ]
    team_calls = [
        ("GET", "/api/team"),
        ("POST", "/api/team/uploads"),
        ("POST", "/api/team/uploads/chunks"),
        ("PUT", "/api/team/uploads/chunks/" + "0" * 32 + "/0"),
        ("POST", "/api/team/uploads/chunks/" + "0" * 32 + "/finish"),
        ("DELETE", "/api/team/uploads/chunks/" + "0" * 32),
    ]
    listed = {
        (method, route.path)
        for route in site.app.routes
        for method in getattr(route, "methods", None) or ()
        if route.path.startswith(("/api/admin", "/api/host", "/api/team"))
    }
    assert len(listed) == len(admin_calls + host_calls + team_calls)  # a new one needs a test

    for method, url in admin_calls:
        assert site.public.request(method, url).status_code == 401, url
        assert team.request(method, url).status_code == 403, url
        assert screen.request(method, url).status_code == 403, url
    for method, url in host_calls:
        for browser in (site.public, team, site.admin):
            assert browser.request(method, url).status_code == 401, url
        wrong = {"Authorization": "Bearer " + "x" * 40}
        assert site.public.request(method, url, headers=wrong).status_code == 401
    for method, url in team_calls:
        assert site.public.request(method, url).status_code == 401
        assert site.admin.request(method, url).status_code == 401
        assert screen.request(method, url).status_code == 401


def test_sign_in_is_limited_and_a_reset_code_signs_the_team_out(site):
    team = site.team("red")
    for _ in range(8):
        wrong = site.public.post("/api/session/team", json={"team": "red", "code": "nope"})
        assert wrong.status_code == 401
    code = site.arena.team("red").code
    blocked = site.public.post("/api/session/team", json={"team": "red", "code": code})
    assert blocked.status_code == 429
    assert team.get("/api/team").status_code == 200
    new = site.admin.post("/api/admin/teams/red/code").json()["code"]
    assert new != code
    assert team.get("/api/team").status_code == 401


def test_join_codes_forgive_case_and_dashes(site):
    site.team("Red")
    code = site.arena.team("Red").code.lower().replace("-", " ")
    answer = site.public.post("/api/session/team", json={"team": "red", "code": code})
    assert answer.json() == {"role": "team", "team": "Red"}


def test_cookies_and_headers_are_safe(tmp_path):
    site = Site(tmp_path)
    secure = TestClient(create_app(Settings(tmp_path / "other", PASSWORD, TOKEN)))
    cookie = secure.post("/api/session/admin", json={"password": PASSWORD}).headers["set-cookie"]
    for flag in ("HttpOnly", "Secure", "SameSite=strict"):
        assert flag in cookie
    page = site.public.get("/api/standings")
    assert "default-src 'self'" in page.headers["content-security-policy"]
    stored = (tmp_path / "data" / "sessions.json").read_text(encoding="utf-8")
    assert site.admin.cookies[COOKIE] not in stored
    assert site.public.get("/docs").status_code == 404
    assert site.public.get("/openapi.json").status_code == 404


def test_cross_site_requests_are_refused(site):
    body, evil = {"kind": "backup"}, {"Origin": "https://evil.example"}
    assert site.admin.post("/api/admin/jobs", json=body, headers=evil).status_code == 403
    same = {"Origin": "http://testserver"}
    assert site.admin.post("/api/admin/jobs", json=body, headers=same).status_code == 201


def test_weak_secrets_stop_the_server(tmp_path):
    with pytest.raises(SettingsError, match="ADMIN_PASSWORD"):
        from_environment(tmp_path, environ={"GLADAITOR_HOST_TOKEN": TOKEN})
    with pytest.raises(SettingsError, match="HOST_TOKEN"):
        from_environment(tmp_path, environ={"GLADAITOR_ADMIN_PASSWORD": PASSWORD})
    assert PASSWORD not in repr(Settings(tmp_path, PASSWORD, TOKEN))


def test_limiter_forgets_old_events():
    now = [0.0]
    limiter = Limiter(2, 10, clock=lambda: now[0])
    limiter.record("a")
    limiter.record("a")
    assert limiter.blocked("a") and not limiter.blocked("b")
    now[0] = 10.0
    assert not limiter.blocked("a")


# ---------------------------------------------------------------- uploads


def test_team_names_match_the_runner_and_are_distinct(site):
    assert TEAM_NAME.pattern == RUNNER_TEAM_NAME.pattern
    site.team("red")
    assert site.admin.post("/api/admin/teams", json={"name": "RED"}).status_code == 409
    assert site.admin.post("/api/admin/teams", json={"name": "../x"}).status_code == 422


def test_bad_uploads_are_refused(tmp_path):
    site = Site(tmp_path, max_upload=1000)
    red = site.team("red")
    assert red.post("/api/team/uploads", content=b"hello").status_code == 422
    assert red.post("/api/team/uploads", content=b"x" * 1001).status_code == 413
    chunks = (b"x" * 400 for _ in range(4))  # no Content-Length to trust
    assert red.post("/api/team/uploads", content=chunks).status_code == 413
    assert site.next_job() is None


def test_uploads_are_rate_limited_and_capped(tmp_path):
    slow = Site(tmp_path / "slow", upload_interval=60.0)
    red = slow.team("red")
    assert slow.upload(red).status_code == 201
    assert slow.upload(red, "again").status_code == 429

    site = Site(tmp_path / "offline")  # the match machine is off, uploads still arrive
    red = site.team("red")
    codes = [site.upload(red, str(n)).status_code for n in range(MAX_UNCHECKED + 1)]
    assert codes == [201] * MAX_UNCHECKED + [429]
    page = red.get("/api/team").json()
    assert page["match_machine_connected"] is False
    assert [u["steps"]["submit"]["ahead"] for u in page["uploads"]] == [4, 3, 2, 1, 0]


def test_each_upload_is_validated_without_queueing_practice(site):
    red = site.team("red")
    site.upload(red, "one")
    site.upload(red, "two")
    site.run_submit(1)
    site.run_submit(2)
    practice = [j for j in site.arena.state.jobs if j.kind == "practice"]
    assert practice == []
    assert site.next_job() is None


def test_a_rejected_bot_shows_its_reason_as_plain_text(site):
    red = site.team("red")
    site.upload(red)
    site.finish(site.next_job(), {"status": "rejected", "reason": "bad\x1b[31m\nLOADOUT"})
    upload = red.get("/api/team").json()["uploads"][0]
    assert (upload["status"], upload["reason"]) == ("rejected", "bad [31m LOADOUT")
    assert site.next_job() is None


# ---------------------------------------------------------------- queue


def test_old_practice_and_checkpoint_jobs_are_cancelled_before_lock(site):
    red = site.team("red")
    site.upload(red)
    site.run_submit()
    practice = site.arena._queue("practice", team="red")
    checkpoint = site.arena._queue("checkpoint")
    assert site.control("checkpoint").status_code == 422
    assert site.control("lock").status_code == 201
    assert site.next_job()["kind"] == "lock"
    assert practice.state == checkpoint.state == "cancelled"


def test_the_lock_waits_for_uploads_that_beat_it(site):
    red = site.team("red")
    assert site.upload(red, "just before").status_code == 201
    assert site.control("lock").status_code == 201
    assert site.upload(red, "just after").status_code == 409

    first = site.next_job()
    assert first["kind"] == "submit"
    site.finish(first, ok=False, error="Docker is not running")
    assert site.next_job() is None  # the lock must not leave this upload behind
    site.admin.post(f"/api/admin/jobs/{first['id']}/retry")
    site.run_submit()
    assert site.next_job()["kind"] == "lock"


def test_dropping_the_lock_opens_submissions_again(site):
    red = site.team("red")
    lock = site.control("lock").json()
    assert site.admin.delete(f"/api/admin/jobs/{lock['id']}").is_success
    assert site.upload(red).status_code == 201


def test_tournament_steps_only_run_in_order(site):
    for kind in ("round_one", "bracket", "clear_lock"):
        assert site.control(kind).status_code == 409, kind
    assert site.control("nonsense").status_code == 422
    assert site.control("lock").status_code == 201
    assert site.control("lock").status_code == 409


def test_round_three_waits_for_quarters_and_old_hosts_cannot_claim_split_jobs(site):
    teams = [f"team{i}" for i in range(8)]
    for name in teams:
        site.upload(site.team(name), name)
        site.run_submit()
    assert site.control("lock").is_success
    site.finish(site.next_job())
    assert site.control("round_one").is_success
    site.run_games("round_one", standings=table(*teams), qualifiers=8)
    assert site.control("round_three").status_code == 409
    response = site.admin.post("/api/admin/jobs", json={"kind": "round_two", "live": True})
    assert response.is_success
    assert site.next_job(supports_live=True) is None
    job = site.next_job(supports_live=True, supports_split_bracket=True)
    assert job["kind"] == "round_two"
    quarters = [
        {
            "id": f"quarter-{i + 1}",
            "round": "quarter",
            "teams": teams[i * 2 : i * 2 + 2],
            "winner": teams[i * 2],
            "decided_by": "walkover",
        }
        for i in range(4)
    ]
    assert site.finish(
        job,
        {"matches": [], "bracket": {"series": quarters, "champion": None, "through_final": False}},
    ).is_success
    assert site.public.get("/api/stage").json()["scene"] == "bracket"
    assert site.public.get("/api/standings").json()["bracket"]["champion"] is None
    assert site.control("round_three").is_success


def test_organisers_see_how_long_the_running_job_needs(site):
    site.upload(site.team("red"))
    job = site.next_job()

    def seconds_left():
        return site.admin.get("/api/admin").json()["seconds_left"]

    assert seconds_left() is None
    site.arena.running.started = "2020-01-01T00:00:00+00:00"
    url = f"/api/host/jobs/{job['id']}/progress"
    site.public.post(url, json={"done": 30, "total": 40}, headers=HOST)
    spent = (datetime.now(UTC) - datetime(2020, 1, 1, tzinfo=UTC)).total_seconds()
    assert seconds_left() == pytest.approx(spent / 3, rel=0.01)


def test_restarts_and_repeated_reports_lose_nothing(site):
    red = site.team("red")
    site.upload(red)
    job = site.next_job()
    assert site.next_job()["id"] == job["id"]  # the match machine restarted
    site.start()  # the server restarted
    assert site.next_job()["id"] == job["id"]
    result = {"status": "accepted", "version": 1, "weapon": "axe"}
    assert site.finish(job, result).is_success
    assert site.finish(job, result).is_success  # sent twice
    assert [j.kind for j in site.arena.state.jobs] == ["submit"]


def test_a_leftover_lock_holds_the_queue_until_an_organiser_clears_it(site):
    red = site.team("red")
    site.upload(red)
    job = site.next_job()
    assert site.next_job(problem="left locked") is None
    assert site.admin.get("/api/admin").json()["host"]["problem"] == "left locked"
    assert site.control("clear_lock").status_code == 201
    clear = site.next_job(problem="left locked")
    assert clear["kind"] == "clear_lock"
    site.finish(clear)
    assert site.next_job()["id"] == job["id"]


# ---------------------------------------------------------------- who sees what


def test_practice_is_private_to_the_two_teams(site):
    red, blue, green = (site.team(n) for n in ("red", "blue", "green"))
    site.upload(red)
    site.run_submit()
    site.run_games("practice", ("red", "blue"))
    match = red.get("/api/team").json()["matches"][0]
    assert match["my_bot"] == {"crash": 1}
    assert blue.get("/api/team").json()["matches"][0]["my_bot"] == {"crash": 2}
    assert "stats" not in match and "failures" not in match
    url = f"/api/matches/{match['id']}/replay"
    seen = {who: b.get(url).status_code for who, b in (("red", red), ("blue", blue))}
    assert seen == {"red": 200, "blue": 200}
    assert green.get(url).status_code == site.public.get(url).status_code == 404
    assert site.public.get("/api/matches/..%2Fstate/replay").status_code == 404


def test_tournament_results_never_reach_the_public(site):
    browsers = {n: site.team(n) for n in ("red", "blue", "green", "gold")}
    for name, browser in browsers.items():
        site.upload(browser, name)
        site.run_submit()
    site.control("lock")
    site.finish(site.next_job())
    before = site.public.get("/api/standings").json()
    site.control("round_one")
    ratings = [{"name": "red", "elo": 9999}]
    everyone = table("red", "blue", "green", "gold")
    site.run_games("round_one", ("red", "blue"), standings=everyone, ratings=ratings)
    site.control("bracket")
    summary = {"champion": "gold", "series": [series("final", ("red", "gold"), "gold")]}
    job = site.next_job()
    game = {"A": "red", "B": "gold", "series": "final", "replay": "g.json.gz"}
    site.finish(job, {"matches": [game | {"result": {"winner": "B"}}], "bracket": summary})

    page = site.public.get("/api/standings").json()
    table_now = page.pop("round_one")
    assert before.pop("round_one") is None
    assert page == before  # Elo included
    assert (table_now["played"], table_now["total"]) == (0, 1)
    assert [row["team"] for row in table_now["standings"]] == ["blue", "gold", "green", "red"]
    assert {(row["rank"], row["points"]) for row in table_now["standings"]} == {(1, 0)}
    secret = [m["id"] for m in site.admin.get("/api/admin/matches").json()]
    assert len(secret) == 2
    for browser in (site.public, *browsers.values()):
        for match in secret:
            assert browser.get(f"/api/matches/{match}").status_code == 404
            assert browser.get(f"/api/matches/{match}/replay").status_code == 404
        assert browser.get("/api/runs/round_one/matches").json() == []
    pages = json.dumps([b.get("/api/team").json() for b in browsers.values()])
    assert "round_one" not in pages and "bracket" not in pages
    assert site.admin.get(f"/api/matches/{secret[0]}/replay").status_code == 200


# ---------------------------------------------------------------- revealing

FIVE = ("one", "two", "three", "four", "five")


ROUND_ONE = [
    ("one", "two", "A", (50, 0)),
    ("three", "four", "A", (40, 0)),
    ("five", "one", None, (0, 0)),
    ("two", "three", "B", (0, 30)),
    ("four", "five", "tie", (20, 20)),
]
BRACKET = [
    ("semi-1", "one", "four", "A"),
    ("semi-1", "four", "one", "B"),
    ("semi-2", "two", "three", None),
    ("semi-2", "two", "three", "B"),
    ("semi-2", "three", "two", "A"),
    ("final", "one", "three", "A"),
    ("final", "three", "one", "B"),
]
DRAW = 5
"""The step before the bracket: all of round one has been shown."""


def confirm(site):
    """Decide about every match that did not finish: it counts for nobody."""
    for match in site.admin.get("/api/admin").json()["undecided"]:
        assert rule(site, match["id"], "nobody").is_success


def rule(site, match, verdict):
    return site.admin.post(f"/api/admin/matches/{match}/ruling", json={"verdict": verdict})


def play_bracket(site, played, summary):
    """Report a bracket. Games in it before keep their replay names."""
    job = site.next_job()
    assert job["kind"] == "bracket"
    matches = [
        {"A": a, "B": b, "series": s, "result": {"winner": w}, "replay": f"{s}{a}{b}{w}.json.gz"}
        for s, a, b, w in played
    ]
    aborted = {"A": "two", "B": "three", "series": "semi-2", "result": None, "seed": 9}
    matches.insert(2, aborted)
    site.finish(job, {"matches": matches, "bracket": summary})
    return job


def finished_event(site):
    """Five teams, round one, and a bracket with a tied game: 'one' beats 'three'."""
    for name in FIVE:
        site.upload(site.team(name), name)
        site.run_submit()
    site.control("lock")
    site.finish(site.next_job())
    site.control("round_one")
    matches = [
        {"A": a, "B": b, "result": {"winner": None if won == "tie" else won}}
        | {"replay": f"r{n}.json.gz", "health_left": health}
        for n, (a, b, won, health) in enumerate(ROUND_ONE)
    ]
    matches[2] = {"A": "five", "B": "one", "result": None}  # aborted
    standings = table("three", "one", "four", "five", "two")
    site.finish(site.next_job(), {"matches": matches, "standings": standings, "ratings": []})
    confirm(site)
    site.control("bracket")
    summary = {
        "champion": "one",
        "series": [
            series("semi-1", ("one", "four"), "one"),
            series("semi-2", ("two", "three"), "three"),
            series("final", ("one", "three"), "one"),
        ],
    }
    play_bracket(site, BRACKET, summary)
    confirm(site)


def bracket_of(site):
    """The public bracket, by series."""
    page = site.public.get("/api/standings").json()["bracket"]
    return {s["id"]: s for s in page["series"]} if page else {}


def test_each_reveal_step_shows_one_more_thing(site):
    finished_event(site)
    games_played = site.arena.latest("bracket")["matches"]
    total = DRAW + 1 + len(games_played)
    assert site.arena.reveal_page()["total"] == total
    order = [m["id"] for m in games_played]
    for step in range(total + 1):
        site.arena.state.revealed = step
        page = site.public.get("/api/standings").json()
        assert page["round_one"]["played"] == min(step, DRAW)
        shown = site.public.get("/api/runs/round_one/matches").json()
        assert len(shown) == min(step, DRAW)
        assert (page["bracket"] is None) == (step <= DRAW)
        parts = bracket_of(site)
        public = {m["id"] for s in parts.values() for m in s["games"]}
        # Nothing public hints at a result that has not been shown.
        assert public == set(order[: max(step - DRAW - 1, 0)])
        for match in order:
            answer = site.public.get(f"/api/matches/{match}")
            assert answer.is_success == (match in public)
        if step > DRAW:
            games = step - DRAW - 1
            assert parts["semi-1"]["winner"] == ("one" if games >= 2 else None)
            assert parts["semi-2"]["winner"] == ("three" if games >= 6 else None)
            finalists = ["one" if games >= 2 else None, "three" if games >= 6 else None]
            assert parts["final"]["teams"] == finalists
            assert page["bracket"]["champion"] == ("one" if games == 8 else None)


def test_standings_grow_with_each_match_shown(site):
    finished_event(site)

    def rows(step):
        site.arena.state.revealed = step
        page = site.public.get("/api/standings").json()["round_one"]
        return [(r["rank"], r["team"], r["points"], r["health"]) for r in page["standings"]]

    assert rows(0) == [(1, team, 0, 0) for team in sorted(FIVE)]  # all equal at the start
    assert rows(1) == [
        (1, "one", 1, 50),
        *((2, team, 0, 0) for team in ("five", "four", "three", "two")),
    ]
    assert rows(4)[:2] == [(1, "three", 2, 70), (2, "one", 1, 50)]
    # The match machine has the last word between equals, once nothing is left to give away.
    assert rows(5)[2:] == [(3, "four", 0.5, 20), (4, "five", 0.5, 20), (5, "two", 0, 0)]


def test_a_winner_of_one_round_does_not_show_up_two_rounds_later(site):
    finished_event(site)
    run = site.arena.latest("bracket")
    run["matches"] = [m | {"series": "quarter-1"} for m in run["matches"][:1]]
    run["bracket"]["series"] = [
        series("quarter-1", ("one", "four"), "one"),
        series("semi-1", ("one", "two"), "one"),
        series("final", ("one", "three"), "one"),
    ]
    run["matches"].append(run["matches"][0] | {"id": "later", "series": "semi-1"})
    site.arena.state.revealed = DRAW + 2
    parts = bracket_of(site)
    assert parts["semi-1"]["teams"][0] == "one"
    assert parts["final"]["teams"] == [None, None]


def test_a_tied_game_counts_for_nobody(site):
    finished_event(site)
    site.arena.state.revealed = DRAW + 1 + 4
    semi = bracket_of(site)["semi-2"]
    assert semi["wins"] == {"two": 0, "three": 0}
    assert len(semi["games"]) == 2  # one of them aborted


def disqualify(site, team, out=True):
    url = f"/api/admin/teams/{team}/disqualify"
    assert site.admin.post(url, json={"disqualified": out}).is_success


def test_a_disqualified_team_leaves_the_revealed_results(site):
    finished_event(site)
    site.arena.state.revealed = DRAW + 9
    disqualify(site, "three")
    page = site.public.get("/api/standings").json()
    assert "three" not in json.dumps(page)
    assert page["bracket"]["champion"] == "one"
    assert [row["rank"] for row in page["round_one"]["standings"]] == [1, 2, 3, 4]


def test_disqualified_teams_are_left_out_of_the_rounds_that_follow(site):
    for name in FIVE:
        site.upload(site.team(name), name)
        site.run_submit()
    site.control("lock")
    site.finish(site.next_job())
    disqualify(site, "five")
    site.control("round_one")
    assert site.next_job()["exclude"] == ["five"]


def test_after_a_disqualification_the_bracket_is_played_again(site):
    finished_event(site)
    site.arena.state.revealed = DRAW + 1 + 2  # the first semi-final has been shown
    shown = {m["id"] for m in bracket_of(site)["semi-1"]["games"]}
    assert site.control("bracket").status_code == 409  # already done
    disqualify(site, "two")  # lost anyway
    assert site.control("bracket").status_code == 409
    disqualify(site, "two", out=False)
    disqualify(site, "three")
    reveal = site.admin.get("/api/admin").json()["reveal"]
    assert "play the bracket again" in reveal["refusal"]
    assert site.arena.state.revealed == DRAW + 3

    assert site.control("bracket").is_success
    summary = {
        "champion": "two",
        "series": [
            series("semi-1", ("one", "four"), "one"),
            series("semi-2", ("two", "three"), "two", "walkover"),
            series("final", ("one", "two"), "two"),
        ],
    }
    games = [*BRACKET[:2], ("final", "one", "two", "B"), ("final", "two", "one", "A")]
    job = site.next_job()
    assert job["exclude"] == ["three"]
    matches = [
        {"A": a, "B": b, "series": s, "result": {"winner": w}, "replay": f"{s}{a}{b}{w}.json.gz"}
        for s, a, b, w in games
    ]
    site.finish(job, {"matches": matches, "bracket": summary})

    assert site.arena.state.revealed == DRAW + 3
    parts = bracket_of(site)
    assert {m["id"] for m in parts["semi-1"]["games"]} == shown
    assert (parts["semi-2"]["winner"], parts["semi-2"]["decided_by"]) == ("two", "walkover")
    assert parts["final"]["teams"] == ["one", "two"] and parts["final"]["winner"] is None
    listed = [m for m in site.admin.get("/api/admin/matches").json() if m["kind"] == "bracket"]
    assert len(listed) == 4
    assert site.arena.reveal_page()["next"] == "one against two"
    assert site.control("bracket").status_code == 409


def no_show_round(site):
    """Round one of three teams, in which 'two' did not start against 'one'."""
    for name in FIVE[:3]:
        site.upload(site.team(name), name)
        site.run_submit()
    site.control("lock")
    site.finish(site.next_job())
    site.control("round_one")
    failure = {"phase": "startup", "kind": "WorkerExitedError", "side": "B", "message": "boom"}
    lost = {"A": "one", "B": "two", "result": None, "seed": 1, "failures": [failure]}
    win = {"result": {"winner": "A"}, "health_left": (30, 0)}
    matches = [
        {"A": "one", "B": "three", "seed": 0, "replay": "r0.json.gz", **win},
        lost | {"awarded": "A", "health_left": (100, 0)},
        {"A": "three", "B": "two", "seed": 2, "replay": "r2.json.gz", **win},
    ]
    report = {"matches": matches, "standings": table("one", "three", "two"), "ratings": []}
    site.finish(site.next_job(), report)
    return report


def undecided(site):
    return site.admin.get("/api/admin").json()["undecided"]


def test_a_win_by_no_show_waits_for_an_organiser(site):
    no_show_round(site)
    [match] = undecided(site)
    assert (match["A"], match["B"], match["awarded"], match["refusal"]) == ("one", "two", "A", None)
    assert match["failures"][0]["message"] == "boom"
    page = site.admin.get("/api/admin").json()
    assert "first decide" in page["controls"]["bracket"]
    assert "first decide" in page["reveal"]["refusal"]
    assert site.control("bracket").status_code == 409
    assert site.order("reveal", step=1).status_code == 409

    assert rule(site, "unknown", "win").status_code == 404
    finished = site.arena.latest("round_one")["matches"][0]["id"]
    assert rule(site, finished, "again").status_code == 409
    assert rule(site, match["id"], "lose").status_code == 422
    assert rule(site, match["id"], "win").is_success
    assert rule(site, match["id"], "nobody").status_code == 409  # decided
    assert site.next_job() is None  # nothing to play
    site.start()  # it is remembered
    page = site.admin.get("/api/admin").json()
    assert page["undecided"] == [] and page["controls"]["bracket"] is None
    assert page["reveal"]["refusal"] is None
    site.arena.state.revealed = 3
    rows = site.public.get("/api/standings").json()["round_one"]["standings"]
    assert [(r["team"], r["points"], r["health"]) for r in rows] == [
        ("one", 2, 130),
        ("three", 1, 30),
        ("two", 0, 0),
    ]


def test_an_organiser_can_have_a_no_show_played_again(site):
    report = no_show_round(site)
    ids = [m["id"] for m in site.arena.latest("round_one")["matches"]]
    assert rule(site, ids[1], "again").is_success
    [match] = undecided(site)
    assert match["refusal"] == "being settled now"
    assert rule(site, ids[1], "win").status_code == 409
    assert "another tournament step" in site.admin.get("/api/admin").json()["controls"]["bracket"]
    job = site.next_job()
    assert (job["kind"], job["step"], job["seed"]) == ("ruling", "round_one", 1)
    assert job["verdict"] == "again"

    again = report["matches"][1] | {"seed": 7}  # it did not start this time either
    site.finish(job, report | {"matches": [report["matches"][0], again, report["matches"][2]]})
    now = [m["id"] for m in site.arena.latest("round_one")["matches"]]
    assert (now[0], now[2]) == (ids[0], ids[2]) and now[1] != ids[1]
    listed = [m["id"] for m in site.admin.get("/api/admin/matches").json()]
    assert listed == now
    assert [m["id"] for m in undecided(site)] == [now[1]]

    assert rule(site, now[1], "nobody").is_success
    job = site.next_job()
    assert (job["seed"], job["verdict"]) == (7, "nobody")
    site.finish(job, ok=False, error="broken")
    assert [m["refusal"] for m in undecided(site)] == [None]  # it can be decided anew
    assert site.admin.post(f"/api/admin/jobs/{job['id']}/retry").is_success
    settled = {k: v for k, v in again.items() if k not in ("awarded", "health_left")}
    assert site.next_job()["id"] == job["id"]
    site.finish(job, report | {"matches": [report["matches"][0], settled, report["matches"][2]]})
    assert undecided(site) == []
    site.arena.state.revealed = 3
    rows = site.public.get("/api/standings").json()["round_one"]["standings"]
    assert {r["team"]: (r["points"], r["failed"]) for r in rows} == {
        "one": (1, 1),
        "three": (1, 0),
        "two": (0, 1),
    }


def test_the_bracket_is_not_shown_while_one_of_its_matches_is_undecided(site):
    finished_event(site)
    site.arena.state.settled.clear()
    site.arena.state.settled += [m["id"] for m in site.arena.latest("round_one")["matches"]]
    assert site.arena.reveal_refusal() is None  # round one can go on
    site.arena.state.revealed = DRAW
    assert "first decide about 1 match" in site.arena.reveal_refusal()
    site.arena.state.revealed = DRAW + 3
    site.arena.settle()  # must not count the undecided one as shown
    assert site.arena.state.revealed == DRAW + 3


def test_a_match_page_shows_bot_health_only_to_its_own_team(site):
    red, blue = site.team("red"), site.team("blue")
    for browser, name in ((red, "red"), (blue, "blue")):
        site.upload(browser, name)
        site.run_submit()
    site.run_games("checkpoint", ("red", "blue"), standings=table("red", "blue"))
    match = site.public.get("/api/runs/checkpoint/matches").json()[0]
    url = f"/api/matches/{match['id']}"
    assert "my_bot" not in site.public.get(url).json()
    assert red.get(url).json()["my_bot"] == {"crash": 1}
    assert blue.get(url).json()["my_bot"] == {"crash": 2}


# ---------------------------------------------------------------- pages


def test_the_built_site_is_served_beside_the_api(tmp_path):
    web = tmp_path / "dist"
    (web / "assets").mkdir(parents=True)
    for page in ("index", *PAGES):
        (web / f"{page}.html").write_text(f"<title>{page}</title>")
    (web / "assets" / "main-1a2b.js").write_text("1")
    site = Site(tmp_path, web=web)
    for path, title in (("/", "index"), *((f"/{page}", page) for page in PAGES)):
        answer = site.public.get(path)
        assert title in answer.text
        assert answer.headers["cache-control"] == "no-cache"
        assert "default-src 'self'" in answer.headers["content-security-policy"]
    script = site.public.get("/assets/main-1a2b.js")
    assert script.headers["content-type"].startswith("text/javascript")
    assert "immutable" in script.headers["cache-control"]
    assert site.public.get("/assets/gone.js").headers["cache-control"] == "no-cache"
    assert site.public.get("/api/standings").headers["cache-control"] == "no-store"
    for path in ("/..%2Fdata%2Fstate.json", "/state.json", "/api/nothing"):
        assert site.public.get(path).status_code == 404


def test_the_server_refuses_a_site_that_was_not_built(tmp_path):
    with pytest.raises(SettingsError, match="build the site"):
        Settings(tmp_path, PASSWORD, TOKEN, web=tmp_path)


# ---------------------------------------------------------------- disqualified


def test_disqualified_teams_leave_public_pages(site):
    red, blue = site.team("red"), site.team("blue")
    for browser, name in ((red, "red"), (blue, "blue")):
        site.upload(browser, name)
        site.run_submit()
    elo = [{"name": "red", "elo": 1510}, {"name": "blue", "elo": 1490}]
    site.run_games("checkpoint", ("red", "blue"), standings=table("red", "blue"), ratings=elo)
    match = site.public.get("/api/runs/checkpoint/matches").json()[0]
    assert site.public.get(f"/api/matches/{match['id']}/replay").status_code == 200

    site.admin.post("/api/admin/teams/red/disqualify", json={"disqualified": True})
    page = site.public.get("/api/standings").json()
    assert "red" not in json.dumps(page)
    assert page["checkpoint"]["standings"][0]["rank"] == 1
    assert site.public.get(f"/api/matches/{match['id']}/replay").status_code == 404
    assert site.public.get("/api/runs/checkpoint/matches").json() == []
    assert site.upload(red, "more").status_code == 403


def test_submitted_code_is_only_for_organisers(site):
    red, blue = site.team("red"), site.team("blue")
    archive = bot_zip()
    upload = red.post("/api/team/uploads", content=archive).json()["id"]
    for browser in (site.public, red, blue):
        assert browser.get(f"/api/admin/uploads/{upload}").status_code in (401, 403)
    assert site.admin.get(f"/api/admin/uploads/{upload}").content == archive
    assert site.admin.get("/api/admin/uploads/..%2Fstate").status_code == 404


def test_the_match_machine_cannot_write_outside_the_replay_folder(site):
    red = site.team("red")
    site.upload(red)
    job = site.next_job()
    for name in ("..%2F..%2Fstate.json.gz", "evil.txt", ".json.gz"):
        url = f"/api/host/jobs/{job['id']}/replays/{name}"
        answer = site.public.put(url, content=gzip.compress(b"{}"), headers=HOST)
        assert answer.status_code in (404, 422), name


def test_live_updates_only_wake_people_who_may_know():
    async def scenario():
        hub = Hub()
        with (
            hub.listen(Viewer().audiences) as public,
            hub.listen(Viewer("team", "red").audiences) as red,
            hub.listen(Viewer("team", "blue").audiences) as blue,
            hub.listen(Viewer("admin").audiences) as admin,
        ):
            hub.publish({"admin", "team:red"})
            assert [e.is_set() for e in (public, red, blue, admin)] == [False, True, False, True]
        stream = hub.stream(frozenset({"public"}))
        assert await anext(stream) == "data: hello\n\n"
        hub.publish({"public"})
        assert await anext(stream) == "data: changed\n\n"
        await stream.aclose()
        assert not hub.full

    asyncio.run(scenario())


def test_the_example_bot_is_a_valid_submission(site, tmp_path):
    from gladaitor_engine import load_bot

    with zipfile.ZipFile(io.BytesIO(site.public.get("/api/example.zip").content)) as archive:
        archive.extractall(tmp_path / "bot")
    assert load_bot(tmp_path / "bot").loadout
