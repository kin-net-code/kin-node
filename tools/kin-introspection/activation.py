"""Small offline reference model with measurements from its actual forward pass.

This is a lexical multi-label prototype, not a semantic encoder. Hidden units are
numbered computational coordinates; this module assigns them no cognitive names.
The implementation uses the standard library and does not request GPU resources.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections.abc import Sequence


LABELS = ("engineering", "security", "governance", "miniatures", "memory")
FEATURE_COUNT = 128
HIDDEN_COUNT = 16
PARAMETER_COUNT = 2149
MAX_INPUT_BYTES = 65536
MODEL_SCHEMA = "kin.topic-activation.model/0.1"
LEXICAL_REPRESENTATION = "kin.lexical.fnv1a128/0.1"
_WORDS = re.compile(r"[a-z]+")
_IDENTIFIER = re.compile(r"[a-z][a-z0-9._:/-]{0,127}\Z")


def _number(value: object) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _validate_text(text: object) -> str:
    if not isinstance(text, str):
        raise ValueError("input must be a string")
    try:
        byte_count = len(text.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise ValueError("input must be valid UTF-8 text") from error
    if byte_count > MAX_INPUT_BYTES:
        raise ValueError("input exceeds byte limit")
    return text


def _validate_labels(values: object, name: str, label_space=LABELS) -> list[str]:
    if not isinstance(values, (list, tuple)):
        raise ValueError(f"{name} must be a list or tuple")
    if any(not isinstance(value, str) or value not in label_space for value in values):
        raise ValueError(f"{name} contains an unknown label")
    if len(values) != len(set(values)):
        raise ValueError(f"{name} contains duplicate labels")
    return list(values)


def encode(text: str) -> list[float]:
    """Return the original prototype's normalized 128-bin lexical features."""
    text = _validate_text(text)
    features = [0.0] * FEATURE_COUNT
    for word in _WORDS.findall(text.lower()):
        word_hash = 2166136261
        for character in word:
            word_hash = ((word_hash ^ ord(character)) * 16777619) & 0xFFFFFFFF
        features[word_hash % FEATURE_COUNT] += 1.0
    norm = math.sqrt(sum(value * value for value in features)) or 1.0
    return [value / norm for value in features]


def _sigmoid(value: float) -> float:
    if value >= 0.0:
        return 1.0 / (1.0 + math.exp(-value))
    exponential = math.exp(value)
    return exponential / (1.0 + exponential)


def activate(
    scores: Sequence[float],
    previous: Sequence[str] = (),
    enter: float = 0.65,
    exit: float = 0.4,
    *,
    label_space: Sequence[str] = LABELS,
) -> list[str]:
    """Apply explicit hysteresis. There is no elapsed-time decay or permission."""
    if not isinstance(scores, (list, tuple)) or len(scores) != len(label_space):
        raise ValueError("scores must contain one value per label")
    if any(not _number(score) or not 0 <= score <= 1 for score in scores):
        raise ValueError("scores must be finite numbers between zero and one")
    previous = _validate_labels(previous, "previous state", label_space)
    if not _number(enter) or not _number(exit) or not 0 <= exit < enter <= 1:
        raise ValueError("thresholds must satisfy 0 <= exit < enter <= 1")
    return [
        label
        for index, label in enumerate(label_space)
        if scores[index] >= (exit if label in previous else enter)
    ]


class ActivationModel:
    """Deterministic small network with private mutable weights.

    Scores are uncalibrated sigmoid outputs. An observation provides factual
    numeric state of this model, not an explanation of a language model's mind.
    """

    def __init__(
        self,
        seed: int = 42,
        *,
        input_dim: int = FEATURE_COUNT,
        labels: Sequence[str] = LABELS,
        representation_id: str = LEXICAL_REPRESENTATION,
    ):
        if type(seed) is not int or not 0 <= seed <= 0xFFFFFFFF:
            raise ValueError("seed must be an unsigned 32-bit integer")
        if type(input_dim) is not int or not 1 <= input_dim <= 4096:
            raise ValueError("input_dim must be between 1 and 4096")
        if not isinstance(labels, (list, tuple)) or not 1 <= len(labels) <= 64:
            raise ValueError("invalid model label count")
        if any(not isinstance(label, str) or not _IDENTIFIER.fullmatch(label) for label in labels):
            raise ValueError("model labels must be compact identifiers")
        if len(labels) != len(set(labels)):
            raise ValueError("model labels must be unique")
        if not isinstance(representation_id, str) or not _IDENTIFIER.fullmatch(representation_id):
            raise ValueError("invalid representation identifier")
        if representation_id == LEXICAL_REPRESENTATION and input_dim != FEATURE_COUNT:
            raise ValueError("lexical representation requires 128 inputs")
        self._input_dim = input_dim
        self._labels = tuple(labels)
        self._representation_id = representation_id
        state = seed

        def random_value() -> float:
            nonlocal state
            state = (1664525 * state + 1013904223) & 0xFFFFFFFF
            return state / 4294967296.0 - 0.5

        self._hidden_weights = [
            [random_value() * 0.2 for _ in range(input_dim + 1)]
            for _ in range(HIDDEN_COUNT)
        ]
        self._output_weights = [
            [random_value() * 0.2 for _ in range(HIDDEN_COUNT + 1)]
            for _ in self._labels
        ]
        self._training_steps = 0
        self._digest_cache: str | None = None
        # A digest and its forward pass must describe the same weights even if
        # a future local adapter uses more than one thread.
        self._lock = threading.RLock()

    @property
    def labels(self) -> tuple[str, ...]:
        return self._labels

    @property
    def input_dim(self) -> int:
        return self._input_dim

    @property
    def representation_id(self) -> str:
        return self._representation_id

    def _features(self, features: Sequence[float]) -> list[float]:
        if not isinstance(features, (list, tuple)) or len(features) != self._input_dim:
            raise ValueError("feature vector has incorrect dimension")
        if any(not _number(value) or not -1 <= value <= 1 for value in features):
            raise ValueError("features must be finite numbers between -1 and 1")
        return [float(value) for value in features]

    def _text_features(self, text: str) -> list[float]:
        if self._representation_id != LEXICAL_REPRESENTATION:
            raise ValueError("text input is unavailable for this representation")
        return encode(text)

    def _forward(self, features: Sequence[float]) -> tuple[list[float], ...]:
        inputs = self._features(features) + [1.0]
        hidden = [
            math.tanh(sum(weight * value for weight, value in zip(row, inputs)))
            for row in self._hidden_weights
        ]
        augmented_hidden = hidden + [1.0]
        logits = [
            sum(weight * value for weight, value in zip(row, augmented_hidden))
            for row in self._output_weights
        ]
        scores = [_sigmoid(value) for value in logits]
        return inputs, hidden, augmented_hidden, logits, scores

    def _digest(self) -> str:
        if self._digest_cache is None:
            representation = {
                "schema": MODEL_SCHEMA,
                "representation": self._representation_id,
                "inputDimensions": self._input_dim,
                "labels": self._labels,
                "hiddenActivation": "tanh",
                "outputActivation": "sigmoid",
                "hiddenWeights": self._hidden_weights,
                "outputWeights": self._output_weights,
            }
            encoded = json.dumps(
                representation, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
            self._digest_cache = hashlib.sha256(encoded).hexdigest()
        return self._digest_cache

    def predict(self, text: str) -> list[float]:
        return self.predict_features(self._text_features(text))

    def predict_features(self, features: Sequence[float]) -> list[float]:
        with self._lock:
            return self._forward(features)[4]

    def inspect(self, text: str, *, internals: bool = False) -> dict:
        """Measure a single real forward pass, without changing model weights.

        Raw text, lexical features and token strings are omitted. Optional hidden
        state is still potentially sensitive derived data and belongs in private
        traces. Lists are detached from model parameters.
        """
        return self.inspect_features(self._text_features(text), internals=internals)

    def inspect_features(self, features: Sequence[float], *, internals: bool = False) -> dict:
        """Measure one pass over an already approved, bounded representation."""
        if type(internals) is not bool:
            raise ValueError("internals must be a boolean")
        with self._lock:
            _, hidden, _, logits, scores = self._forward(features)
            observation = {
                "modelDigest": self._digest(),
                "modelSchema": MODEL_SCHEMA,
                "representation": self._representation_id,
                "trainingSteps": self._training_steps,
                "scores": scores,
            }
            if internals:
                observation["hidden"] = hidden
                observation["logits"] = logits
            return observation

    def train(self, text: str, targets: Sequence[str], lr: float = 0.1) -> None:
        """Perform one explicitly requested supervised update. Never automatic."""
        self.train_features(self._text_features(text), targets, lr)

    def train_features(self, features: Sequence[float], targets: Sequence[str], lr: float = 0.1) -> None:
        targets = _validate_labels(targets, "targets", self._labels)
        if not _number(lr) or not 0 < lr <= 1:
            raise ValueError("learning rate must be finite and in (0, 1]")
        with self._lock:
            inputs, hidden, augmented_hidden, _, scores = self._forward(features)
            output_error = [
                score - float(label in targets)
                for score, label in zip(scores, self._labels)
            ]
            # Compute both gradients against the same pre-update parameters.
            hidden_error = [
                (1.0 - value * value)
                * sum(
                    error * row[index]
                    for error, row in zip(output_error, self._output_weights)
                )
                for index, value in enumerate(hidden)
            ]
            for row, error in zip(self._output_weights, output_error):
                for index, value in enumerate(augmented_hidden):
                    row[index] -= lr * error * value
            for row, error in zip(self._hidden_weights, hidden_error):
                for index, value in enumerate(inputs):
                    row[index] -= lr * error * value
            self._training_steps += 1
            self._digest_cache = None

    def status(self) -> dict:
        with self._lock:
            return {
                "modelDigest": self._digest(),
                "modelSchema": MODEL_SCHEMA,
                "trainingSteps": self._training_steps,
                "parameterCount": (self._input_dim + 1) * HIDDEN_COUNT + (HIDDEN_COUNT + 1) * len(self._labels),
                "inputDimensions": self._input_dim,
                "representation": self._representation_id,
                "labels": list(self._labels),
                "executionDevice": "cpu",
                "scoresCalibrated": False,
            }
