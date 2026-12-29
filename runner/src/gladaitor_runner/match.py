"""Run a match with two persistent workers. Only the engine resolves game actions."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from time import monotonic
from typing import Any, TypeVar

import gladaitor_engine as ge

from .archive import ArchiveSource
from .competition import Account, CompetitionPolicy, Status
from .execution import Backend, BotSource, DockerCleanupError
from .process import BotProcess, RequestTimeoutError, TimedFrame, WorkerExitedError
from .protocol import WorkerExecutionError, WorkerOutputError

_T = TypeVar("_T")
_A, _B = ge.Side.A, ge.Side.B
_WAIT = next(action for action in ge.ALL_ACTIONS if action.type is ge.ActionType.WAIT)

LiveShow = Callable[[str, dict[str, Any]], Awaitable[str | None]]


@dataclass(frozen=True)
class Failure:
    """Execution facts, independent of replay notes and competition policy."""

    phase: str
    kind: str
    message: str
    side: str | None = None
    turn: int | None = None
    returncode: int | None = None


class MatchError(RuntimeError):
    """An aborted match, possibly with independent failures on both sides."""

    def __init__(self, failures: list[Failure]) -> None:
        """Keep every side-specific failure for tournament reporting."""
        self.failures = failures
        super().__init__(
            " | ".join(f"{f.phase} {f.side or '-'} {f.kind}: {f.message}" for f in failures)
        )

    @property
    def cleanup_uncertain(self) -> bool:
        """Whether a Docker worker still needs operator reconciliation."""
        return any(
            f.kind == DockerCleanupError.__name__ and f.phase == "cleanup" for f in self.failures
        )


class LiveShowError(RuntimeError):
    """The stage could not accept an update."""


class LiveRulingError(MatchError):
    """An incomplete fight that the organiser already ruled on."""

    def __init__(self, failures: list[Failure], awarded: str | None) -> None:
        """Carry the settled winner, if one was awarded."""
        super().__init__(failures)
        self.awarded = awarded


@dataclass(frozen=True)
class CompletedMatch:
    """Verified outcome and elapsed local wall time, including worker lifecycle."""

    result: ge.MatchResult
    seed: int
    elapsed: float
    replay: Path
    accounting: dict[str, ge.JSONObject] | None = None


async def _pair(
    left: Awaitable[_T],
    right: Awaitable[_T],
    bots: list[BotProcess],
    phase: str,
    turn: int | None = None,
) -> tuple[_T, _T]:
    # gather preserves A/B order and lets both sides finish their own cleanup.
    a, b = await asyncio.gather(left, right, return_exceptions=True)
    failures = []
    for side, bot, value in zip((_A, _B), bots, (a, b), strict=True):
        if isinstance(value, asyncio.CancelledError):
            raise value
        if isinstance(value, BaseException):
            if isinstance(value, DockerCleanupError):
                cleanup: Exception | None = value
            else:
                failures.append(
                    Failure(
                        phase,
                        type(value).__name__,
                        str(value)[:500],
                        side.name,
                        turn,
                        bot.returncode,
                    )
                )
                cleanup = bot.cleanup_error if bot.cleanup_error is not value else None
            if cleanup is not None:
                failures.append(
                    Failure(
                        "cleanup",
                        type(cleanup).__name__,
                        str(cleanup),
                        side.name,
                        None if isinstance(cleanup, DockerCleanupError) else turn,
                        bot.returncode,
                    )
                )
    if failures:
        raise MatchError(failures)
    assert not isinstance(a, BaseException) and not isinstance(b, BaseException)
    return a, b


async def _close(bots: list[BotProcess]) -> None:
    task = asyncio.create_task(
        _pair(
            bots[0].close(retry_uncertain=False),
            bots[1].close(retry_uncertain=False),
            bots,
            "cleanup",
        )
    )
    cancelled = None
    while not task.done():
        try:
            await asyncio.wait((task,))
        except asyncio.CancelledError as exc:
            cancelled = exc
    if cancelled is not None:
        raise cancelled from task.exception()
    task.result()


async def _resolve(bot: BotProcess, frame: TimedFrame) -> tuple[ge.Action, Status]:
    # Only known participant outcomes are eligible for penalties. Protocol,
    # transport, startup and cleanup failures propagate through _pair.
    original: Exception
    try:
        raw = await bot.finish_frame(frame)
    except RequestTimeoutError as exc:
        status: Status = "timeout"
        original = exc
    except WorkerOutputError as exc:
        status = "invalid"
        original = exc
    except (WorkerExecutionError, WorkerExitedError) as exc:
        status = "crash"
        original = exc
    else:
        move = ge.parse_action(raw)
        return (move, "ok") if move is not None else (_WAIT, "invalid")
    try:
        await bot.close(retry_uncertain=False)
    except Exception as cleanup:
        raise original from cleanup
    return _WAIT, status


async def _restart(
    bots: list[BotProcess], side: ge.Side, loadout: ge.Loadout, account: Account
) -> None:
    if bots[side].retired:
        # Publish the replacement before yielding so cancellation always closes it.
        bots[side] = bots[side].replacement()
        if await bots[side].start() != loadout:
            raise ValueError("restart changed the original loadout")
        account.restarts += 1


async def _competition_turn(
    bots: list[BotProcess],
    state: ge.MatchState,
    accounts: dict[ge.Side, Account],
) -> tuple[tuple[ge.Action, ge.Action], dict[ge.Side, ge.JSONObject], dict[ge.Side, str]]:
    turn = state.turn + 1
    observations = {side: ge.observation(state, side) for side in ge.Side}
    for side in ge.Side:
        observations[side]["clock"] = accounts[side].clock()
    frames = await _pair(
        bots[_A].collect_frame(observations[_A], accounts[_A].budget_ns),
        bots[_B].collect_frame(observations[_B], accounts[_B].budget_ns),
        bots,
        "action",
        turn,
    )
    # Neither reply is decoded or adjudicated while a participant clock is running.
    results = await _pair(
        _resolve(bots[_A], frames[_A]), _resolve(bots[_B], frames[_B]), bots, "response", turn
    )
    notes: dict[ge.Side, ge.JSONObject] = {}
    limits: dict[ge.Side, str] = {}
    aborted = []
    for side in ge.Side:
        _, status = results[side]
        reason = accounts[side].record(status, frames[side].elapsed_ns)
        if status != "ok":
            notes[side] = {"status": status}
        if status == "timeout" and accounts[side].policy.timeout_recovery == "abort":
            aborted.append(
                Failure(
                    "policy", "RequestTimeoutError", "timeout recovery disabled", side.name, turn
                )
            )
        if reason:
            limits[side] = reason
    if aborted:
        raise MatchError(aborted)
    return (results[_A][0], results[_B][0]), notes, limits


async def _development_turn(
    bots: list[BotProcess], state: ge.MatchState
) -> tuple[tuple[ge.Action, ge.Action], dict[ge.Side, ge.JSONObject]]:
    obs_a, obs_b = ge.observation(state, _A), ge.observation(state, _B)
    raw = await _pair(
        bots[_A].request_action(obs_a),
        bots[_B].request_action(obs_b),
        bots,
        "action",
        state.turn + 1,
    )
    parsed = [ge.parse_action(value) for value in raw]
    notes: dict[ge.Side, ge.JSONObject] = {
        side: {"status": "invalid"} for side in ge.Side if parsed[side] is None
    }
    return (parsed[_A] or _WAIT, parsed[_B] or _WAIT), notes


async def _play(
    bots: list[BotProcess],
    seed: int,
    writer: ge.ReplayWriter,
    accounts: dict[ge.Side, Account],
    live: LiveShow | None,
) -> ge.MatchResult:
    loadouts = await _pair(bots[_A].start(), bots[_B].start(), bots, "startup")
    state = ge.new_match(*loadouts, seed)
    writer.start(state)
    if live is not None:
        await live("start", writer.to_json())
    while state.outcome is None:
        if accounts:
            moves, notes, limits = await _competition_turn(bots, state, accounts)
            if limits:
                if accounts[_A].policy.on_limit == "abort":
                    raise MatchError(
                        [
                            Failure("policy", "LimitReached", reason, side.name, state.turn + 1)
                            for side, reason in limits.items()
                        ]
                    )
                detail = "; ".join(f"{side.name}={reason}" for side, reason in limits.items())
                writer.record_forfeit(state, limits.keys(), detail)
                state = ge.forfeit(state, limits.keys(), detail)
                break
        else:
            moves, notes = await _development_turn(bots, state)
        stepped = ge.step(state, *moves)
        entry = writer.record_turn(moves, stepped, notes)
        if live is not None:
            await live("turn", entry)
        state = stepped.state
        if accounts and state.outcome is None and any(bot.retired for bot in bots):
            await _pair(
                _restart(bots, _A, loadouts[_A], accounts[_A]),
                _restart(bots, _B, loadouts[_B], accounts[_B]),
                bots,
                "restart",
                state.turn + 1,
            )
    writer.finish(state)
    assert state.outcome is not None
    return state.outcome


async def _play_and_close(
    bots: list[BotProcess],
    seed: int,
    writer: ge.ReplayWriter,
    accounts: dict[ge.Side, Account],
    live: LiveShow | None,
) -> ge.MatchResult:
    try:
        result = await _play(bots, seed, writer, accounts, live)
    except BaseException as primary:
        try:
            await _close(bots)
        except MatchError as cleanup:
            if isinstance(primary, MatchError):
                added = [f for f in cleanup.failures if f not in primary.failures]
                if added:
                    raise MatchError([*primary.failures, *added]) from primary
            elif isinstance(primary, Exception):
                original = Failure("engine", type(primary).__name__, str(primary)[:500])
                raise MatchError([original, *cleanup.failures]) from primary
            else:
                primary.add_note(str(cleanup))
                if isinstance(primary, asyncio.CancelledError) and primary.__cause__ is None:
                    raise primary from cleanup
        raise
    await _close(bots)
    return result


async def run_match(
    bot_a: BotSource,
    bot_b: BotSource,
    *,
    seed: int = 0,
    backend: Backend = "local",
    timeout: float = 5.0,
    competition: CompetitionPolicy | None = None,
    replay: str | Path,
    live: LiveShow | None = None,
) -> CompletedMatch:
    """Run two persistent workers and atomically save a verified completed replay.

    Raises:
        MatchError: A worker, engine, cleanup or replay operation failed.
    """
    started = monotonic()
    path = Path(replay)
    bots = [
        BotProcess(bot_a, action_timeout=timeout, backend=backend),
        BotProcess(bot_b, action_timeout=timeout, backend=backend),
    ]
    accounts = {side: Account(competition) for side in ge.Side} if competition else {}
    meta: ge.JSONObject = {}
    if competition:
        meta["provisional_competition"] = asdict(competition)
    submissions: ge.JSONObject = {
        side: source.identifier
        for side, source in (("A", bot_a), ("B", bot_b))
        if isinstance(source, ArchiveSource)
    }
    if submissions:
        meta["submissions"] = submissions
    writer = ge.ReplayWriter(meta or None)
    phase = "engine"
    try:
        result = await _play_and_close(bots, seed, writer, accounts, live)
        exits = [
            Failure(
                "cleanup",
                "WorkerExitedError",
                f"worker exited with status {bot.returncode}",
                side.name,
                result.turn,
                bot.returncode,
            )
            for side, bot in zip((_A, _B), bots, strict=True)
            if bot.returncode != 0 and not bot.retired
        ]
        if exits:
            raise MatchError(exits)
        phase = "replay"
        if ge.verify_replay(writer.to_json()) != result:
            raise ValueError("verified result differs from played match")
        path.parent.mkdir(parents=True, exist_ok=True)
        writer.save(path)
    except (MatchError, LiveShowError):
        raise
    except Exception as exc:
        raise MatchError([Failure(phase, type(exc).__name__, str(exc)[:500])]) from exc
    accounting = {side.name: account.summary() for side, account in accounts.items()} or None
    return CompletedMatch(result, seed, monotonic() - started, path, accounting)


async def run_on_stage(
    a: BotSource, b: BotSource, names: tuple[str, str], live: LiveShow, **options: Any
) -> CompletedMatch:
    """Play one fight in front of the audience and settle failures before continuing."""
    while True:
        await live("intro", {"A": names[0], "B": names[1]})
        try:
            completed = await run_match(a, b, live=live, **options)
        except MatchError as exc:
            if exc.cleanup_uncertain:
                raise
            sides = {f.side for f in exc.failures}
            failed = next(iter(sides)) if len(sides) == 1 else None
            eligible = any(f.phase in ("startup", "restart") for f in exc.failures)
            offered = {"A": "B", "B": "A"}.get(failed or "") if eligible else None
            verdict = await live(
                "ruling",
                {
                    "offered": offered,
                    "failures": [
                        {"kind": f.kind, "phase": f.phase, "side": f.side} for f in exc.failures
                    ],
                },
            )
            if verdict == "again":
                continue
            awarded = offered if verdict == "win" else None
            await live("result", {"awarded": awarded})
            raise LiveRulingError(exc.failures, awarded) from exc
        await live("result", {"result": completed.result.to_json()})
        return completed
