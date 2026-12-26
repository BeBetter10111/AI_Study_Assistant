CORRECTNESS_WEIGHT = 0.6
SPEED_WEIGHT = 0.3
HINT_PENALTY_WEIGHT = 0.1

# Response-time threshold (seconds): answers within this time count as "fast"
# and receive the full speed score; slower answers get a gradually decreasing
# speed score down to 0 (never negative).
FAST_RESPONSE_THRESHOLD_S = 30.0

# Maximum number of hints counted toward the penalty — prevents the penalty
# from exceeding its weight if a student requests hints many times.
MAX_HINTS_CONSIDERED = 5


def compute_reward(is_correct: bool, response_time_s: float, hints_used: int) -> float:
    """Compute the reward in the range [0, 1] from the result of one attempt.

    - correctness: 1.0 if answered correctly, otherwise 0.0.
    - speed: the faster than FAST_RESPONSE_THRESHOLD_S, the higher the score.
    - hint penalty: each hint used gradually subtracts points, up to MAX_HINTS_CONSIDERED uses.
    """
    if response_time_s < 0:
        raise ValueError("response_time_s can not be negative.")
    if hints_used < 0:
        raise ValueError("hints_used can not be negative.")

    correctness_score = 1.0 if is_correct else 0.0

    clamped_time = min(response_time_s, FAST_RESPONSE_THRESHOLD_S)
    speed_score = 1.0 - (clamped_time / FAST_RESPONSE_THRESHOLD_S)

    clamped_hints = min(hints_used, MAX_HINTS_CONSIDERED)
    hint_penalty = clamped_hints / MAX_HINTS_CONSIDERED

    reward = (
        CORRECTNESS_WEIGHT * correctness_score
        + SPEED_WEIGHT * speed_score
        - HINT_PENALTY_WEIGHT * hint_penalty
    )

    # Clamp the result to [0, 1] so floating-point errors do not push it
    # out of range if the weights are tuned later.
    return max(0.0, min(1.0, reward))


# --- School learners (child mode, users.grade_level set) ------------------------------------------------------
# A 6-year-old reads slowly: rewarding speed punishes reading, not understanding. Only correctness and how much
# help was needed count. A wrong answer is 0 whatever the time; each hint lowers a correct answer's reward.
KID_HINT_PENALTY = 0.2
KID_MAX_HINTS_CONSIDERED = 3


def compute_kid_reward(is_correct: bool, hints_used: int) -> float:
    """Reward ∈ [0, 1] for a school learner: correct without help = 1.0, -0.2 per hint (max 3), wrong = 0."""
    if hints_used < 0:
        raise ValueError("hints_used can not be negative.")
    if not is_correct:
        return 0.0
    return max(0.0, 1.0 - KID_HINT_PENALTY * min(hints_used, KID_MAX_HINTS_CONSIDERED))
