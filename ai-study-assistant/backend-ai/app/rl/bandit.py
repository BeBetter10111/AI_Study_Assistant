"""Thompson sampling over the difficulty levels (easy / medium / hard).

Each level is an arm. The arms are not independent: a learner who does well at "medium" will do well at "easy". So
the bandit keeps one belief about the learner's ability, θ ~ Normal(μ, σ²), and each level has a fixed offset d_k:

    P(doing well at level k) = 1 / (1 + exp(-(θ - d_k)))

(a structured bandit: the arms share θ, so one answer teaches all of them, and it converges in a few answers where
three independent Beta arms needed dozens.)

* **Learning** — after a reward r ∈ [0, 1] at level k (``app.rl.reward``; a fractional reward counts as a fractional
  success), μ and σ² follow the usual one-step Gaussian (Laplace) update of a logistic model. σ² then grows by
  ``DRIFT``, so older answers count less and the belief follows a learner who improves or slips.
* **Choosing (Thompson sampling)** — draw one θ from the belief and serve the level whose success chance for that θ
  is closest to ``TARGET``. The aim is practice the learner gets right about 3 times in 4 (hard enough to learn,
  easy enough not to give up); taking the highest chance would serve "easy" for ever. While σ is large the draws
  spread and nearby levels get tried (exploration); as answers come in σ shrinks and the choice settles.
* School learners move at most one level per answer, so a 6-year-old never jumps from easy straight to hard.
"""
from __future__ import annotations

import math
import random
from typing import Optional, Sequence, Tuple

LEVELS = 3
OFFSETS: Sequence[float] = (-1.5, 0.0, 1.5)   # d_k for easy, medium, hard
PRIOR: Tuple[float, float] = (-1.0, 2.0)      # (μ, σ²): a new learner starts on "easy" (right ~6 times in 10), unsure
TARGET = 0.75
DRIFT = 0.1                                    # σ² added after every answer: forgetting
MAX_VAR = 2.0

Belief = Tuple[float, float]


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def belief_of(state: dict) -> Belief:
    """The state's belief, or the prior for a state saved before the bandit (or a damaged one)."""
    raw = state.get("ability")
    if (isinstance(raw, list) and len(raw) == 2 and all(isinstance(v, (int, float)) for v in raw)
            and math.isfinite(raw[0]) and math.isfinite(raw[1]) and raw[1] > 0):
        return float(raw[0]), float(raw[1])
    return PRIOR


def chance(mu: float, level: int) -> float:
    """Expected success chance at ``level`` for ability ``mu`` (for logs and reports)."""
    return _sigmoid(mu - OFFSETS[level])


def update(belief: Belief, served: int, reward: float) -> Belief:
    """The belief after ``reward`` (0..1) at level ``served``."""
    mu, var = belief
    r = max(0.0, min(1.0, float(reward)))
    p = _sigmoid(mu - OFFSETS[served])
    info = p * (1.0 - p)
    mu = mu + var * (r - p) / (1.0 + var * info)
    var = 1.0 / (1.0 / var + info)
    return mu, min(MAX_VAR, var + DRIFT)


def choose(belief: Belief, current: int, rng: Optional[random.Random] = None,
           max_step: Optional[int] = None) -> int:
    """The level to serve next. ``max_step``: how far from ``current`` it may move (None = anywhere)."""
    rng = rng or random.Random()
    current = max(0, min(int(current), LEVELS - 1))
    lo, hi = (0, LEVELS - 1) if max_step is None else (max(0, current - max_step), min(LEVELS - 1, current + max_step))
    theta = rng.gauss(belief[0], math.sqrt(belief[1]))
    return min(range(lo, hi + 1), key=lambda k: (abs(_sigmoid(theta - OFFSETS[k]) - TARGET), abs(k - current)))
