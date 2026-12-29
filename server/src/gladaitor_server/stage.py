"""What the screens in the hall show, and when.

The server keeps the time, so a refreshed screen resumes at the right turn and two screens
agree. A match becomes public when it ends here, never when it starts: its replay contains
its own result.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any, Final

from .access import Viewer
from .arena import Arena, ArenaError, Scene, Stage, match_view

JSON = dict[str, Any]
BEAT: Final = 0.6
"""Seconds per turn at normal speed. The same as ``BEAT_MS`` in ``web/src/viewer/``."""
INTRO: Final = 6.0
HOLD: Final = 2.5
"""Seconds the arena stays in view after the last turn."""
RESULT: Final = 6.0
BREAK: Final = 5.0
"""Seconds the standings or the bracket stay up while a round plays on by itself."""
MIN_SPEED: Final = 0.25
MAX_SPEED: Final = 8.0
MAX_PLAYLIST: Final = 50
_FEATURED: Final = 8
_TICK: Final = 0.2
_log = logging.getLogger(__name__)


class Director:
    """Runs the stage. Its state lives in the arena's, so a reveal is saved in one step."""

    def __init__(self, arena: Arena, clock: Callable[[], float] = time.time) -> None:
        """Take over the stage where it was left."""
        self._arena = arena
        self._clock = clock

    @property
    def _stage(self) -> Stage:
        return self._arena.state.stage

    async def run(self) -> None:
        """Move the show along for as long as the server runs."""
        while True:
            try:
                self.tick()
            except Exception:  # the show must go on, for example after a full disk
                _log.exception("the stage could not move on")
            await asyncio.sleep(_TICK)

    # ------------------------------------------------------------ time

    def _match_seconds(self, match_id: str) -> float:
        return self._turns(match_id) * BEAT + HOLD

    def _turns(self, match_id: str) -> int:
        _, match = self._arena.find(match_id)
        return int((match.get("result") or {}).get("turn", 0))

    def _elapsed(self) -> float:
        """Seconds into the scene; a match counts them at normal speed."""
        stage = self._stage
        if not stage.playing:
            return stage.at
        return stage.at + max(self._clock() - stage.since, 0.0) * self._rate()

    def _rate(self) -> float:
        return self._stage.speed if self._stage.scene == "match" else 1.0

    def _left(self) -> float | None:
        """Seconds until the scene ends by itself, or ``None`` if it does not."""
        stage = self._stage
        if not stage.playing:
            return None
        lengths: dict[Scene, float] = {}
        if stage.match is not None:
            lengths = {
                "intro": INTRO,
                "match": self._match_seconds(stage.match),
                "result": RESULT,
            }
        elif stage.auto is not None:
            lengths = {"standings": BREAK, "bracket": BREAK}
        if stage.scene not in lengths:
            return None
        return max(lengths[stage.scene] - self._elapsed(), 0.0) / self._rate()

    def tick(self) -> None:
        """Move on if the scene is over, or if its match may no longer be shown."""
        stage = self._stage
        if stage.match is not None and self._arena.has_hidden_team(stage.match):
            self._after_result()
        elif self._left() == 0:
            if stage.scene == "intro":
                self._show("match")
            elif stage.scene == "match":
                self._end_match()
            elif stage.scene == "result":
                self._after_result()
            else:
                self._play_on()

    # ------------------------------------------------------------ scenes

    def _show(self, scene: Scene, match: str | None = None, *, public: bool = False) -> None:
        stage = self._stage
        stage.scene, stage.at, stage.since, stage.playing = scene, 0.0, self._clock(), True
        if scene in ("intro", "match", "result"):
            stage.match = match or stage.match
        else:
            stage.match = None
        self._save(public=public)

    def _save(self, *, public: bool = False) -> None:
        self._arena.save("screen", *(["public"] if public else []))

    def _end_match(self) -> None:
        """Release the match on stage and show its result."""
        arena, ended = self._arena, self._stage.match
        if ended is not None and ended == self._due():
            arena.settle()
            arena.state.revealed += 1
            arena.settle()
        elif ended is not None and ended not in arena.released():
            self._stage.shown.append(ended)
        self._show("result", public=True)

    def _due(self) -> str | None:
        """The tournament match whose turn it is."""
        match = coming[0].match if (coming := self._arena.coming()) else None
        return str(match["id"]) if match and self._arena.playable(match) else None

    def _after_result(self) -> None:
        """Go on after a match, also when it was taken off for a disqualified team."""
        ended = self._stage.match
        kind = self._arena.find(ended)[0]["kind"] if ended is not None else None
        if self._stage.auto is None and self._play_next():
            return
        if kind == "round_one":
            self._show("standings", public=True)
        elif kind == "bracket":
            champion = (self._arena.bracket_page() or {}).get("champion")
            self._show("champion" if champion else "bracket", public=True)
        else:
            self._show("idle", public=True)

    def _play_on(self) -> None:
        """Start the next match of the round that plays by itself, or stop at its end."""
        coming = self._arena.coming()
        due = self._due()
        if (
            due is not None
            and coming[0].round == self._stage.auto
            and self._arena.reveal_refusal() is None
        ):
            self._show("intro", due)
        else:
            self._stage.auto = None
            self._save()

    def _play_next(self) -> bool:
        playlist = self._stage.playlist
        while playlist:
            match = playlist.pop(0)
            if self.refusal(match) is None:  # a team may have been disqualified since
                self._show("intro", match)
                return True
        return False

    # ------------------------------------------------------------ organisers

    def refusal(self, match_id: str) -> str | None:
        """Why a match cannot go on stage, or ``None`` if it can."""
        run, match = self._arena.find(match_id)
        if not match.get("replay"):
            return "this match has no replay"
        if self._arena.has_hidden_team(match_id):
            return "a disqualified team played in this match"
        if run["kind"] in ("round_one", "bracket") and match_id not in self._arena.released():
            return "tournament matches are shown in order: use the tournament controls"
        return None

    def play(self, match_id: str) -> None:
        """Put a match on stage now. A match it interrupts is not released."""
        self._check(match_id)
        if match_id in self._stage.playlist:
            self._stage.playlist.remove(match_id)
        self._stage.auto = None
        self._show("intro", match_id)

    def add(self, match_id: str) -> None:
        """Put a match at the end of the playlist."""
        self._check(match_id)
        if match_id in self._stage.playlist:
            raise ArenaError(409, "already in the playlist")
        if len(self._stage.playlist) >= MAX_PLAYLIST:
            raise ArenaError(409, "the playlist is full")
        self._stage.playlist.append(match_id)
        self._save()

    def _check(self, match_id: str) -> None:
        if (reason := self.refusal(match_id)) is not None:
            raise ArenaError(409, reason)

    def remove(self, match_id: str) -> None:
        """Take a match off the playlist."""
        if match_id not in self._stage.playlist:
            raise ArenaError(404, "not in the playlist")
        self._stage.playlist.remove(match_id)
        self._save()

    def set_playing(self, playing: bool) -> None:
        """Pause or resume the match on stage."""
        self._need_match()
        self._mark()
        self._stage.playing = playing
        self._save()

    def set_speed(self, speed: float) -> None:
        """Change how fast matches play, from this moment on."""
        self._mark()
        self._stage.speed = speed
        self._save()

    def _mark(self) -> None:
        """Count the time so far at the old speed."""
        self._stage.at, self._stage.since = self._elapsed(), self._clock()

    def _need_match(self) -> None:
        if self._stage.match is None:
            raise ArenaError(409, "no match is on stage")

    def restart(self) -> None:
        """Play the match on stage from its first turn."""
        self._need_match()
        self._show("match")

    def skip(self) -> None:
        """Go to the result, then to whatever comes next."""
        if self._stage.scene in ("intro", "match"):
            self._end_match()
        elif self._stage.scene == "result":
            self._after_result()
        elif self._stage.auto is not None:
            self._play_on()
        elif not self._play_next():
            raise ArenaError(409, "the playlist is empty")

    def show(self, scene: Scene) -> None:
        """Leave the match, without releasing it, for a scene that has none."""
        bracket = self._arena.bracket_page()
        if scene == "bracket" and bracket is None:
            raise ArenaError(409, "the bracket is not revealed yet")
        if scene == "champion" and not (bracket or {}).get("champion"):
            raise ArenaError(409, "the champion is not revealed yet")
        self._stage.auto = None
        self._show(scene)

    def reveal_next(self, step: int, *, auto: bool = False) -> None:
        """Play the next tournament match, or show the draw. ``auto`` plays the round out.

        ``step`` is the step the organiser asked for, so a second press or a second
        organiser cannot reveal two things.
        """
        arena = self._arena
        if self._stage.scene in ("intro", "match"):
            raise ArenaError(409, "wait for the match on stage to end")
        if (reason := arena.reveal_refusal()) is not None:
            raise ArenaError(409, reason)
        if step != arena.state.revealed + 1:
            raise ArenaError(409, "that step was already revealed")
        arena.settle()
        coming = arena.coming()
        if not coming:  # all that was left were matches of disqualified teams
            self._stage.auto = None
            self._show("bracket" if arena.bracket_page() else "standings", public=True)
            return
        self._stage.auto = coming[0].round if auto else None
        if (due := self._due()) is not None:
            self._show("intro", due)
            return
        arena.state.revealed += 1
        arena.settle()
        self._show("bracket", public=True)

    def stop_auto(self) -> None:
        """Wait after the match on stage instead of playing the round out."""
        self._stage.auto = None
        self._save()

    # ------------------------------------------------------------ page

    def page(self, viewer: Viewer) -> JSON:
        """What a screen needs. Organisers also get the playlist."""
        stage, elapsed = self._stage, self._elapsed()
        match, playing, speed, left = stage.match, stage.playing, stage.speed, self._left()
        if stage.scene == "idle":
            match, elapsed = self._featured()
            playing, speed = True, 1.0
            left = self._match_seconds(match) - elapsed if match else None
        turns = self._turns(match) if match else 0
        timed = stage.scene in ("idle", "match")
        due = self._due()
        listed = stage.playlist[0] if stage.playlist else None
        ahead = (due or listed) if stage.auto is not None else (listed or due)
        page: JSON = {
            "scene": stage.scene,
            "match": self._view(match) if match else None,
            "turns": turns,
            "turn": min(elapsed / BEAT, turns) if timed else 0,
            "match_seconds": self._match_seconds(match) if match else 0,
            "playing": playing,
            "speed": speed,
            "ends_in": left,
            "next": self._view(ahead) if ahead else None,
        }
        if viewer.role == "admin":
            page["playlist"] = [self._view(m) for m in stage.playlist]
            page["speed"] = stage.speed
            page["auto"] = stage.auto is not None
            page["round"] = self._round()
        return page

    def _round(self) -> JSON | None:
        """What is left of the round that is being shown, and how long it takes to watch."""
        coming = self._arena.coming()
        if not coming:
            return None
        left = [
            step.match["id"]
            for step in coming
            if step.round == coming[0].round and step.match and self._arena.playable(step.match)
        ]
        extra = INTRO + RESULT + BREAK
        seconds = sum(self._match_seconds(m) / self._stage.speed + extra for m in left)
        return {"number": coming[0].round, "matches": len(left), "seconds": round(seconds)}

    def _view(self, match_id: str) -> JSON:
        run, match = self._arena.find(match_id)
        number = run["matches"].index(match) + 1 if run["kind"] == "round_one" else None
        return match_view(match, None) | {
            "kind": run["kind"],
            "series": match.get("series"),
            "number": number,
        }

    def _featured(self) -> tuple[str | None, float]:
        """The public match an idle stage loops now, and how far into it the loop is."""
        arena, released = self._arena, self._arena.released()
        matches = list(released[-_FEATURED:])
        if not matches and (checkpoint := arena.latest("checkpoint")) is not None:
            playable = (m["id"] for m in checkpoint["matches"] if m.get("replay"))
            visible = (m for m in playable if not arena.has_hidden_team(m))
            matches = [m for m, _ in zip(visible, range(_FEATURED), strict=False)]
        if not matches:
            return None, 0.0
        lengths = [self._match_seconds(m) for m in matches]
        at = self._elapsed() % sum(lengths)
        for match, length in zip(matches, lengths, strict=True):
            if at < length:
                return match, at
            at -= length
        return matches[-1], 0.0
