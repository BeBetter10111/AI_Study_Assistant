from enum import StrEnum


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
