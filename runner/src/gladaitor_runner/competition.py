"""Provisional competition policy and independent integer time ledgers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from gladaitor_engine import JSONObject

Status = Literal["ok", "invalid", "crash", "timeout"]
_NS_PER_MS = 1_000_000


@dataclass(frozen=True)
class CompetitionPolicy:
    """Opt-in experimental rules. Zero disables a failure threshold."""

    action_ms: int = 100
    bank_ms: int = 10_000
    bank_mode: Literal["total", "overtime"] = "total"
    timeout_recovery: Literal["restart", "abort"] = "restart"
    timeout_limit: int = 3
    crash_limit: int = 3
    invalid_limit: int = 0
    on_limit: Literal["forfeit", "abort"] = "forfeit"

    def __post_init__(self) -> None:
        """Reject impossible budgets and unknown recovery settings before launch."""
        for value in (self.action_ms, self.bank_ms):
            if type(value) is not int or not 0 < value <= 2**31 - 1:
                raise ValueError("action and bank milliseconds must be positive 32-bit integers")
        for value in (self.timeout_limit, self.crash_limit, self.invalid_limit):
            if type(value) is not int or value < 0:
                raise ValueError("failure limits must be nonnegative integers")
        if self.timeout_recovery not in ("restart", "abort"):
            raise ValueError("unknown timeout recovery policy")
        if self.bank_mode not in ("total", "overtime") or self.on_limit not in ("forfeit", "abort"):
            raise ValueError("unknown competition policy")


@dataclass
class Account:
    """Per-side counters survive worker replacement. All internal times are ns."""

    policy: CompetitionPolicy
    remaining_ns: int = field(init=False)
    elapsed_ns: int = 0
    attempts: int = 0
    timeouts: int = 0
    crashes: int = 0
    invalid: int = 0
    restarts: int = 0

    def __post_init__(self) -> None:
        """Grant the initial bank exactly once."""
        self.remaining_ns = self.policy.bank_ms * _NS_PER_MS

    @property
    def budget_ns(self) -> int:
        """Compute the next hard bound for this side."""
        allowance = self.policy.action_ms * _NS_PER_MS
        if self.policy.bank_mode == "overtime":
            return allowance + self.remaining_ns
        return min(allowance, self.remaining_ns)

    def clock(self) -> JSONObject:
        """Expose only this side's pre-turn budget under the reserved clock key."""
        return {
            "action_ms": self.policy.action_ms,
            "bank_mode": self.policy.bank_mode,
            "remaining_ns": self.remaining_ns,
            "budget_ns": self.budget_ns,
        }

    def record(self, status: Status, elapsed_ns: int) -> str | None:
        """Charge one attempt and return a limit reason, if reached."""
        if elapsed_ns < 0 or elapsed_ns > self.budget_ns:
            raise ValueError("elapsed time outside action budget")
        self.attempts += 1
        self.elapsed_ns += elapsed_ns
        free = self.policy.action_ms * _NS_PER_MS if self.policy.bank_mode == "overtime" else 0
        self.remaining_ns -= max(0, elapsed_ns - free)
        self.timeouts += status == "timeout"
        self.crashes += status == "crash"
        self.invalid += status == "invalid"
        if self.remaining_ns == 0 and self.policy.bank_mode == "total":
            return "bank_exhausted"
        for name, count, limit in (
            ("timeouts", self.timeouts, self.policy.timeout_limit),
            ("crashes", self.crashes, self.policy.crash_limit),
            ("invalid", self.invalid, self.policy.invalid_limit),
        ):
            if limit and count >= limit:
                return f"{limit}_{name}"
        return None

    def summary(self) -> JSONObject:
        """Include the final unplayed attempt when a limit ends the match."""
        return {
            "attempts": self.attempts,
            "elapsed_ns": self.elapsed_ns,
            "remaining_ns": self.remaining_ns,
            "timeouts": self.timeouts,
            "crashes": self.crashes,
            "invalid": self.invalid,
            "restarts": self.restarts,
        }
