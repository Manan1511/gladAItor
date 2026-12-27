"""The opponent-move predictor: a small neural network in pure Python.

It reads an observation from our side and predicts a distribution over the enemy's eight
actions this turn. It has one hidden layer, and its weights are a JSON file far under the
1 MB the design doc allows. The match sandbox has no numpy, so inference and training use
only the standard library. Training a fresh model on a laptop CPU takes minutes.

The feature encoder (:func:`features`) is also the Gymnasium wrapper's observation vector.
"""

from __future__ import annotations

import json
import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Final

import gladaitor_engine as ge

from .board import Fighter, Observation, as_observation, distance, fire_distance, gift_target, pos

ACTION_KEYS: Final = tuple(
    action.type.value if action.dir is None else f"move_{action.dir.name}"
    for action in ge.ALL_ACTIONS
)
"""Model output order: ``move_N, move_E, move_S, move_W, attack, guard, special, wait``."""
_WEAPONS: Final = ("gladius", "spear", "axe")
_SHIELDS: Final = ("parma", "scutum")
MODEL_FORMAT: Final = "gladaitor-oppmodel/1"


def action_index(action: Mapping[str, object] | None) -> int:
    """Index of an action JSON in :data:`ACTION_KEYS` (anything unknown counts as wait)."""
    if action is None:
        return ACTION_KEYS.index("wait")
    kind = action.get("type")
    key = f"move_{action.get('dir')}" if kind == "move" else str(kind)
    return ACTION_KEYS.index(key) if key in ACTION_KEYS else ACTION_KEYS.index("wait")


def _fighter(f: Fighter, size: int) -> list[float]:
    scale = size - 1
    x, y = pos(f)
    out = [x / scale, y / scale, f["hp"] / 130, f["hp"] / max(f["max_hp"], 1)]
    out += [1.0 if f["weapon"] == w else 0.0 for w in _WEAPONS]
    out += [1.0 if f["shield"] == s else 0.0 for s in _SHIELDS]
    out += [
        min(f["special_ready_in"], 5) / 5,
        min(f["attack_ready_in"], 1),
        f["guard_streak"] / 2,
        f["effects"]["helmet"]["absorb"] / 12,
        f["effects"]["laurel"]["turns_left"] / 4,
    ]
    last = [0.0] * len(ACTION_KEYS)
    last[action_index(f["last_action"])] = 1.0
    return out + last


def features(raw: Mapping[str, object]) -> list[float]:
    """Encode an observation as a fixed-length vector of floats, roughly in ``[-1, 1]``."""
    obs: Observation = as_observation(raw)
    board = obs["board"]
    size = board["size"]
    me, enemy = obs["you"], obs["enemy"]
    here, there = pos(me), pos(enemy)
    dx, dy = (there[0] - here[0]) / (size - 1), (there[1] - here[1]) / (size - 1)
    gift = gift_target(obs["gift"])
    gift_gap = [
        (distance(here, gift) - distance(there, gift)) / size if gift else 0.0,
        1.0 if gift else 0.0,
    ]
    context = [
        obs["turn"] / obs["max_turns"],
        board["burning_rings"] / (size // 2),
        dx,
        dy,
        distance(here, there) / (2 * (size - 1)),
        fire_distance(here, board) / size,
        fire_distance(there, board) / size,
        *gift_gap,
    ]
    return context + _fighter(me, size) + _fighter(enemy, size)


FEATURE_COUNT: Final = 9 + 2 * (4 + 3 + 2 + 5 + 8)


@dataclass(slots=True)
class OpponentModel:
    """A one-hidden-layer network: ``tanh`` hidden units, softmax over the 8 actions."""

    w1: list[list[float]]
    b1: list[float]
    w2: list[list[float]]
    b2: list[float]

    @classmethod
    def fresh(cls, hidden: int = 32, seed: int = 0) -> OpponentModel:
        """Small random weights (Xavier scaling) from a fixed seed."""
        rng = random.Random(seed)
        s1, s2 = math.sqrt(1 / FEATURE_COUNT), math.sqrt(1 / hidden)
        return cls(
            [[rng.gauss(0, s1) for _ in range(FEATURE_COUNT)] for _ in range(hidden)],
            [0.0] * hidden,
            [[rng.gauss(0, s2) for _ in range(hidden)] for _ in ACTION_KEYS],
            [0.0] * len(ACTION_KEYS),
        )

    def _forward(self, x: Sequence[float]) -> tuple[list[float], list[float]]:
        hidden = [
            math.tanh(b + sum(w * v for w, v in zip(row, x, strict=True)))
            for row, b in zip(self.w1, self.b1, strict=True)
        ]
        logits = [
            b + sum(w * h for w, h in zip(row, hidden, strict=True))
            for row, b in zip(self.w2, self.b2, strict=True)
        ]
        return hidden, _softmax(logits)

    def predict(self, observation: Mapping[str, object]) -> list[float]:
        """Probability of each enemy action, in :data:`ACTION_KEYS` order."""
        return self._forward(features(observation))[1]

    def train_step(self, x: Sequence[float], label: int, rate: float) -> float:
        """One SGD step on cross-entropy; returns the sample's loss before the step."""
        hidden, probs = self._forward(x)
        grad_out = [p - (1.0 if k == label else 0.0) for k, p in enumerate(probs)]
        grad_hidden = [
            (1 - h * h) * sum(grad_out[k] * self.w2[k][j] for k in range(len(grad_out)))
            for j, h in enumerate(hidden)
        ]
        for k, g in enumerate(grad_out):
            row = self.w2[k]
            for j, h in enumerate(hidden):
                row[j] -= rate * g * h
            self.b2[k] -= rate * g
        for j, g in enumerate(grad_hidden):
            if g:
                row = self.w1[j]
                for i, v in enumerate(x):
                    row[i] -= rate * g * v
                self.b1[j] -= rate * g
        return -math.log(max(probs[label], 1e-12))

    def loss(self, samples: Sequence[tuple[Sequence[float], int]]) -> float:
        """Mean cross-entropy over ``samples``."""
        total = sum(-math.log(max(self._forward(x)[1][y], 1e-12)) for x, y in samples)
        return total / max(len(samples), 1)

    def accuracy(self, samples: Sequence[tuple[Sequence[float], int]]) -> float:
        """Share of ``samples`` whose most likely action is the label."""
        hits = 0
        for x, y in samples:
            probs = self._forward(x)[1]
            hits += probs.index(max(probs)) == y
        return hits / max(len(samples), 1)

    def to_json(self) -> dict[str, object]:
        """Serialise the weights (rounded to 6 decimals to keep the file small)."""

        def r(values: Sequence[float]) -> list[float]:
            return [round(v, 6) for v in values]

        return {
            "format": MODEL_FORMAT,
            "features": FEATURE_COUNT,
            "actions": list(ACTION_KEYS),
            "w1": [r(row) for row in self.w1],
            "b1": r(self.b1),
            "w2": [r(row) for row in self.w2],
            "b2": r(self.b2),
        }

    @classmethod
    def from_json(cls, raw: Mapping[str, object]) -> OpponentModel:
        """Load weights written by :meth:`to_json`.

        Raises:
            ValueError: If the file is not a model in this format or has the wrong shape.
        """
        if raw.get("format") != MODEL_FORMAT or raw.get("actions") != list(ACTION_KEYS):
            raise ValueError(f"not a {MODEL_FORMAT} model")
        model = cls(
            _matrix(raw.get("w1"), "w1"),
            _vector(raw.get("b1"), "b1"),
            _matrix(raw.get("w2"), "w2"),
            _vector(raw.get("b2"), "b2"),
        )
        hidden = len(model.b1)
        shapes_ok = (
            hidden > 0
            and len(model.w1) == hidden
            and all(len(row) == FEATURE_COUNT for row in model.w1)
            and len(model.w2) == len(model.b2) == len(ACTION_KEYS)
            and all(len(row) == hidden for row in model.w2)
        )
        if not shapes_ok:
            raise ValueError("model weights have the wrong shape for this kit version")
        return model

    def save(self, path: str | Path) -> None:
        """Write the model as JSON."""
        Path(path).write_text(
            json.dumps(self.to_json(), separators=(",", ":")), encoding="utf-8", newline="\n"
        )

    @classmethod
    def load(cls, path: str | Path) -> OpponentModel:
        """Read a model written by :meth:`save`."""
        return cls.from_json(json.loads(Path(path).read_text(encoding="utf-8")))


def pretrained() -> OpponentModel:
    """The baseline model shipped with the kit, trained on the house league."""
    text = resources.files(__package__).joinpath("data/oppmodel.json").read_text("utf-8")
    return OpponentModel.from_json(json.loads(text))


def train(
    samples: Sequence[tuple[Sequence[float], int]],
    *,
    hidden: int = 32,
    epochs: int = 4,
    rate: float = 0.02,
    seed: int = 0,
    validation: float = 0.1,
    start: OpponentModel | None = None,
) -> tuple[OpponentModel, dict[str, float]]:
    """Train (or fine-tune ``start``) with plain SGD and report held-out metrics.

    The split and the sample order come from ``seed``, so a rerun gives the same model.
    """
    if not samples:
        raise ValueError("no training samples")
    rng = random.Random(seed)
    order = list(range(len(samples)))
    rng.shuffle(order)
    cut = int(len(order) * validation)
    held = [samples[i] for i in order[:cut]]
    fit = [samples[i] for i in order[cut:]]
    model = start or OpponentModel.fresh(hidden, seed)
    for epoch in range(epochs):
        rng.shuffle(fit)
        step = rate / (1 + epoch)
        for x, y in fit:
            model.train_step(x, y, step)
    report = {"train_samples": float(len(fit)), "validation_samples": float(len(held))}
    if held:
        report["validation_loss"] = model.loss(held)
        report["validation_accuracy"] = model.accuracy(held)
    return model, report


def _vector(value: object, name: str) -> list[float]:
    if not isinstance(value, list) or not all(
        isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v) for v in value
    ):
        raise ValueError(f"model field {name!r} must be a list of finite numbers")
    return [float(v) for v in value]


def _matrix(value: object, name: str) -> list[list[float]]:
    if not isinstance(value, list):
        raise ValueError(f"model field {name!r} must be a list of rows")
    return [_vector(row, name) for row in value]


def _softmax(logits: Sequence[float]) -> list[float]:
    top = max(logits)
    exps = [math.exp(v - top) for v in logits]
    total = sum(exps)
    return [e / total for e in exps]
