"""The web server's rules: who may do what, when, and what they can see."""

from __future__ import annotations

import asyncio
import gzip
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
from gladaitor_server.reveal import step_count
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
        ("POST", "/api/admin/jobs"),
        ("POST", "/api/admin/jobs/x/retry"),
        ("DELETE", "/api/admin/jobs/x"),
    ]
    host_calls = [
        ("POST", "/api/host/jobs/next"),
        ("GET", "/api/host/uploads/0000000000000000"),
        ("POST", "/api/host/jobs/x/progress"),
        ("POST", "/api/host/jobs/x/result"),
        ("PUT", "/api/host/jobs/x/replays/match-0001.json.gz"),
    ]
    team_calls = [("GET", "/api/team"), ("POST", "/api/team/uploads")]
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
    assert site.public.get("/api/stage").status_code == 401
    assert team.get("/api/stage").status_code == 401
    assert screen.get("/api/stage").status_code == site.admin.get("/api/stage").status_code == 200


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


def test_a_newer_version_replaces_waiting_practice_but_not_unchecked_uploads(site):
    red = site.team("red")
    site.upload(red, "one")
    site.upload(red, "two")
    site.run_submit(1)
    site.run_submit(2)
    practice = [j for j in site.arena.state.jobs if j.kind == "practice"]
    assert [j.state for j in practice] == ["cancelled", "waiting"]


def test_a_rejected_bot_shows_its_reason_as_plain_text(site):
    red = site.team("red")
    site.upload(red)
    site.finish(site.next_job(), {"status": "rejected", "reason": "bad\x1b[31m\nLOADOUT"})
    upload = red.get("/api/team").json()["uploads"][0]
    assert (upload["status"], upload["reason"]) == ("rejected", "bad [31m LOADOUT")
    assert site.next_job() is None


# ---------------------------------------------------------------- queue


def test_uploads_during_a_checkpoint_wait_their_turn(site):
    red, blue = site.team("red"), site.team("blue")
    for browser in (red, blue):
        site.upload(browser, str(id(browser)))
        site.run_submit()
    assert site.control("checkpoint").status_code == 201
    running = site.next_job()
    assert running["kind"] == "checkpoint"  # ahead of both practice jobs
    assert site.upload(red, "new").status_code == 201
    assert red.get("/api/team").json()["uploads"][0]["steps"]["submit"]["ahead"] == 1
    site.finish(running, {"matches": [], "ratings": [], "standings": table("red", "blue")})
    assert site.next_job()["kind"] == "submit"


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
    for kind in ("checkpoint", "final", "bracket", "clear_lock"):
        assert site.control(kind).status_code == 409, kind
    assert site.control("nonsense").status_code == 422
    assert site.control("lock").status_code == 201
    assert site.control("lock").status_code == 409


def test_organisers_see_how_long_the_running_job_needs(site):
    site.upload(site.team("red"))
    site.run_submit()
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
    assert [j.kind for j in site.arena.state.jobs] == ["submit", "practice"]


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


def test_final_and_bracket_results_never_reach_the_public(site):
    browsers = {n: site.team(n) for n in ("red", "blue", "green", "gold")}
    for name, browser in browsers.items():
        site.upload(browser, name)
        site.run_submit()
    site.control("lock")
    site.finish(site.next_job())
    before = site.public.get("/api/standings").json()
    site.control("final")
    ratings = [{"name": "red", "elo": 9999}]
    site.run_games("final", ("red", "blue"), standings=table("red"), ratings=ratings)
    site.control("bracket")
    site.run_games("bracket", ("red", "gold"), bracket={"champion": "gold-secret"})

    assert site.public.get("/api/standings").json() == before  # Elo included
    secret = [m["id"] for m in site.admin.get("/api/admin/matches").json()]
    assert len(secret) == 2
    for browser in (site.public, *browsers.values()):
        for match in secret:
            assert browser.get(f"/api/matches/{match}").status_code == 404
            assert browser.get(f"/api/matches/{match}/replay").status_code == 404
        assert browser.get("/api/runs/final/matches").json() == []
    pages = json.dumps([b.get("/api/team").json() for b in browsers.values()])
    assert "gold-secret" not in pages and "final" not in pages
    assert site.admin.get(f"/api/matches/{secret[0]}/replay").status_code == 200


# ---------------------------------------------------------------- revealing

FIVE = ("one", "two", "three", "four", "five")


def finished_event(site):
    """Five teams, a final, and a bracket with a tied game: 'one' beats 'three'."""
    for name in FIVE:
        site.upload(site.team(name), name)
        site.run_submit()
    site.control("lock")
    site.finish(site.next_job())
    site.control("final")
    site.run_games("final", ("one", "two"), standings=table(*FIVE))
    site.control("bracket")
    job = site.next_job()
    played = [
        ("semi-1", "one", "four", "A"),
        ("semi-1", "four", "one", "B"),
        ("semi-2", "two", "three", None),
        ("semi-2", "two", "three", "B"),
        ("semi-2", "three", "two", "A"),
        ("final", "one", "three", "A"),
        ("final", "three", "one", "B"),
    ]
    matches = [
        {"A": a, "B": b, "series": s, "result": {"winner": w}, "replay": f"g{n}.json.gz"}
        for n, (s, a, b, w) in enumerate(played)
    ]
    matches.insert(2, {"A": "two", "B": "three", "series": "semi-2", "result": None})  # aborted
    series = {
        "semi-1": {"high": "one", "low": "four", "wins": {}, "winner": "one"},
        "semi-2": {"high": "two", "low": "three", "wins": {}, "winner": "three"},
        "final": {"high": "one", "low": "three", "wins": {}, "winner": "one"},
    }
    site.finish(job, {"matches": matches, "bracket": {"champion": "one", "series": series}})


def test_each_reveal_step_shows_one_more_thing(site):
    finished_event(site)
    runs = {kind: site.arena.latest(kind) for kind in ("final", "bracket")}
    assert step_count(*runs.values()) == 5 + 7
    shown = []
    for step in range(13):
        site.arena.state.revealed = step
        page = site.public.get("/api/standings").json()
        places = [row["rank"] for row in (page["final"] or {"standings": []})["standings"]]
        series = (page["bracket"] or {"series": {}})["series"]
        games = [m for s in series.values() for m in s["games"]]
        shown.append((places, len(games)))
        # Nothing public hints at a result that has not been shown.
        assert (page["bracket"] is None) == (step < 5)
        assert bool(site.public.get("/api/runs/final/matches").json()) == (step >= 5)
        public = {m["id"] for m in games}
        for match in runs["bracket"]["matches"]:
            answer = site.public.get(f"/api/matches/{match['id']}")
            assert answer.is_success == (match["id"] in public)
        if step >= 5:
            assert series["semi-1"]["winner"] == ("one" if step >= 7 else None)
            assert series["semi-2"]["winner"] == ("three" if step >= 10 else None)
            assert series["final"]["high"] == ("one" if step >= 7 else None)
            assert series["final"]["low"] == ("three" if step >= 10 else None)
            assert page["bracket"]["champion"] == ("one" if step == 12 else None)
    assert [p for p, _ in shown[:6]] == [[], [5], [4, 5], [3, 4, 5], [2, 3, 4, 5], [1, 2, 3, 4, 5]]
    assert [n for _, n in shown] == [0] * 6 + [1, 2, 3, 4, 5, 6, 7]


def test_a_tied_game_counts_for_nobody(site):
    finished_event(site)
    site.arena.state.revealed = 5 + 3
    semi = site.public.get("/api/standings").json()["bracket"]["series"]["semi-2"]
    assert semi["wins"] == {"two": 0, "three": 0}
    assert len(semi["games"]) == 1


def test_a_disqualified_team_leaves_the_revealed_results(site):
    finished_event(site)
    site.arena.state.revealed = 12
    site.admin.post("/api/admin/teams/three/disqualify", json={"disqualified": True})
    page = site.public.get("/api/standings").json()
    assert "three" not in json.dumps(page)
    assert page["bracket"]["champion"] == "one"


def test_a_match_page_shows_bot_health_only_to_its_own_team(site):
    red, blue = site.team("red"), site.team("blue")
    for browser, name in ((red, "red"), (blue, "blue")):
        site.upload(browser, name)
        site.run_submit()
    site.control("checkpoint")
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
    site.control("checkpoint")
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
