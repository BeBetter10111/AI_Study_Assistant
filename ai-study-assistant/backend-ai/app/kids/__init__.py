"""Child mode: age-appropriate prompts and safety checks for school learners (``users.grade_level`` is set).

* :mod:`app.kids.prompts`    — system prompts tailored to the grade, and the fixed replies children see.
* :mod:`app.kids.moderation` — input screening (self-harm, abuse, sexual, dangerous, personal info) and output
  checks (unsafe content, stray CJK characters from the LLM).

Adult learners (``grade_level`` is NULL) never go through this package, so their behaviour is unchanged.
"""
from typing import Any, Optional


def grade_of(user: Any) -> Optional[int]:
    """The learner's grade (1–12) when child mode applies, else None."""
    grade = getattr(user, "grade_level", None)
    if isinstance(grade, int) and 1 <= grade <= 12:
        return grade
    return None
