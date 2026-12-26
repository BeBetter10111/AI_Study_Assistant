import pytest

from asa_common.education import SchoolStage, school_stage_for


@pytest.mark.parametrize(("grade", "stage"), [
    (None, None),
    (1, SchoolStage.PRIMARY),
    (5, SchoolStage.PRIMARY),
    (6, SchoolStage.LOWER_SECONDARY),
    (9, SchoolStage.LOWER_SECONDARY),
    (10, SchoolStage.UPPER_SECONDARY),
    (12, SchoolStage.UPPER_SECONDARY),
    (0, None),
    (13, None),
])
def test_school_stage_boundaries(grade, stage):
    assert school_stage_for(grade) is stage
