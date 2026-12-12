from datetime import timedelta

import pytest
from pydantic import ValidationError

from cold_case.models import CheckLogResult, Reading, ViolationWindow


def test_naive_timestamp_is_rejected():
    # 1:30 AM on 1 Nov 2026 happened twice in Chicago; without an offset it is ambiguous.
    with pytest.raises(ValidationError):
        Reading(taken_at="2026-11-01T01:30:00", temp_f=60)


def test_the_two_fall_back_readings_stay_distinct_and_ordered():
    first = Reading(taken_at="2026-11-01T01:30:00-05:00", temp_f=60)  # CDT
    second = Reading(taken_at="2026-11-01T01:30:00-06:00", temp_f=60)  # CST
    assert (second.taken_at - first.taken_at).total_seconds() == 3600
    assert first.taken_at < second.taken_at


def test_other_offsets_are_converted_to_chicago_time():
    reading = Reading(taken_at="2026-12-15T14:00:00Z", temp_f=62)
    assert reading.taken_at.utcoffset() == timedelta(hours=-6)  # CST
    assert reading.taken_at.hour == 8  # 14:00 UTC is 8:00 AM in Chicago


@pytest.mark.parametrize("temp", [-30, 12, 68, 120])
def test_plausible_temperatures_are_accepted(temp):
    Reading(taken_at="2026-12-15T08:00:00-06:00", temp_f=temp)


@pytest.mark.parametrize("temp", [-31, 121, 680])
def test_implausible_temperatures_are_rejected(temp):
    with pytest.raises(ValidationError):
        Reading(taken_at="2026-12-15T08:00:00-06:00", temp_f=temp)


def _reading(time: str, temp: float) -> Reading:
    return Reading(taken_at=f"2026-12-15T{time}-06:00", temp_f=temp)


def test_window_summaries_are_calculated_from_the_readings():
    window = ViolationWindow(
        readings=[_reading("07:00:00", 63), _reading("05:00:00", 60), _reading("06:00:00", 58)],
        required_min_f=66,
    )
    assert [r.temp_f for r in window.readings] == [60, 58, 63]  # sorted oldest first
    assert window.start.hour == 5
    assert window.end.hour == 7
    assert window.lowest_f == 58
    assert window.reading_count == 3
    # Calculated values are included when the tool returns the window as JSON.
    assert window.model_dump()["lowest_f"] == 58


def test_window_rejects_a_reading_that_meets_the_minimum():
    with pytest.raises(ValidationError):
        ViolationWindow(readings=[_reading("05:00:00", 66)], required_min_f=66)


def test_window_needs_at_least_one_reading():
    with pytest.raises(ValidationError):
        ViolationWindow(readings=[], required_min_f=66)


@pytest.mark.parametrize("field", ["readings_checked", "readings_out_of_season"])
def test_check_log_result_rejects_negative_counts(field):
    counts = {"readings_checked": 5, "readings_out_of_season": 0, field: -1}
    with pytest.raises(ValidationError):
        CheckLogResult(**counts, violations=[])
