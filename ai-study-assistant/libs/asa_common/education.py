from enum import StrEnum
from typing import Any, Optional


class SchoolStage(StrEnum):
    PRIMARY = "primary"
    LOWER_SECONDARY = "lower_secondary"
    UPPER_SECONDARY = "upper_secondary"


def school_stage_for(grade: int | None) -> SchoolStage | None:
    """Teaching stage derived from the grade on a school profile."""
    if grade is None or not 1 <= grade <= 12:
        return None
    if grade <= 5:
        return SchoolStage.PRIMARY
    if grade <= 9:
        return SchoolStage.LOWER_SECONDARY
    return SchoolStage.UPPER_SECONDARY


def grade_of(user: Any) -> Optional[int]:
    """The learner's grade (1–12) when child mode applies, else None."""
    grade = getattr(user, "grade_level", None)
    if isinstance(grade, int) and 1 <= grade <= 12:
        return grade
    return None
