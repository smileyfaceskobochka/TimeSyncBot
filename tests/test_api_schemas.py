"""Contract tests for the API DTO schemas."""
from server.api.schemas import LessonDTO


def _lesson(**overrides) -> LessonDTO:
    fields = dict(
        pair_number=2,
        start_time="10:00",
        end_time="11:30",
        subject="Математика",
    )
    fields.update(overrides)
    return LessonDTO(**fields)


def test_subgroup_padded_string_is_normalised():
    assert _lesson(subgroup="01").subgroup == 1


def test_subgroup_non_numeric_is_none():
    assert _lesson(subgroup="1 п/г").subgroup is None


def test_subgroup_none_stays_none():
    assert _lesson(subgroup=None).subgroup is None


def test_subgroup_int_stays_int():
    assert _lesson(subgroup=2).subgroup == 2
