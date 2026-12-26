"""Difficulty levels and the threshold rule shared by quizzes and code practice."""

DIFFICULTY_LEVELS = ["easy", "medium", "hard"]
PROMOTE_THRESHOLD = 0.7
DEMOTE_THRESHOLD = 0.35


def next_index(idx: int, reward: float) -> int:
    """Shared policy (quiz and code practice): high reward => up one level, low => down one level, otherwise unchanged."""
    idx = max(0, min(int(idx), len(DIFFICULTY_LEVELS) - 1))
    if reward >= PROMOTE_THRESHOLD:
        return min(idx + 1, len(DIFFICULTY_LEVELS) - 1)
    if reward <= DEMOTE_THRESHOLD:
        return max(idx - 1, 0)
    return idx
