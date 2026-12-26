"""Reward signal of the coding level (level.py)."""

# A programming problem takes minutes, not seconds, so speed is not a fair signal there. What says "this level is
# right for me" is solving it without many wrong submissions and without leaning on hints.
PRACTICE_WRONG_PENALTY = 0.12
PRACTICE_HINT_PENALTY = 0.2
PRACTICE_MAX_WRONG_CONSIDERED = 4


def compute_practice_reward(solved: bool, wrong_attempts: int, hints_used: int) -> float:
    """Reward ∈ [0, 1] for a code-practice problem: solved, few wrong attempts, few hints => high; giving up/stuck => 0."""
    if wrong_attempts < 0 or hints_used < 0:
        raise ValueError("wrong_attempts and hints_used can not be negative.")
    if not solved:
        return 0.0
    reward = (1.0
              - PRACTICE_WRONG_PENALTY * min(wrong_attempts, PRACTICE_MAX_WRONG_CONSIDERED)
              - PRACTICE_HINT_PENALTY * min(hints_used, 3))
    return max(0.0, min(1.0, reward))
