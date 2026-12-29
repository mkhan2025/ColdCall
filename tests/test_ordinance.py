"""Tests for the heat ordinance rules. All data is made up."""

from datetime import date

import pytest

from cold_case.models import HeatingSystem, Reading
from cold_case.ordinance import (
    MAX_GAP,
    Rule,
    applicable_rule,
    find_violations,
    is_heat_season,
    is_two_pipe_transition,
    required_minimum_f,
    rule_description,
)

STANDARD = HeatingSystem.STANDARD
TWO_PIPE = HeatingSystem.TWO_PIPE


def reading(when: str, temp_f: float) -> Reading:
    """A made-up reading. `when` must include its UTC offset (CST is -06:00, CDT -05:00)."""
    return Reading(taken_at=when, temp_f=temp_f)


# --- Heat season --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 9, 14), False),  # the day before the season starts
        (date(2026, 9, 15), True),  # first day
        (date(2026, 12, 31), True),  # the season wraps around New Year...
        (date(2027, 1, 1), True),  # ...so both sides of it count
        (date(2027, 5, 31), True),  # last full day
        (date(2027, 6, 1), False),  # "until June 1": excluded, so we never over-claim
        (date(2027, 7, 4), False),  # summer
    ],
)
def test_is_heat_season(day, expected):
    assert is_heat_season(day) is expected


# --- Two-pipe transition (calendar-only) ----------------------------------------------


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 9, 15), True),  # fall transition starts with the season
        (date(2026, 10, 1), True),
        (date(2026, 10, 15), True),
        (date(2026, 10, 16), True),
        (date(2027, 1, 15), False),  # mid-winter: normal day/night rules
        (date(2027, 4, 30), True),
        (date(2027, 5, 1), True),  # earliest possible spring day
        (date(2027, 5, 31), True),
        (date(2027, 6, 1), False),  # season is over, so no transition either
        (date(2026, 11, 1), False),
        (date(2027, 3, 31), False),
    ],
)
def test_is_two_pipe_transition(day, expected):
    assert is_two_pipe_transition(day) is expected


# --- Which rule applies -------------------------------------------------------------


@pytest.mark.parametrize(
    ("when", "system", "expected"),
    [
        ("2026-12-15T08:29:00-06:00", STANDARD, Rule.OVERNIGHT),
        ("2026-12-15T08:30:00-06:00", STANDARD, Rule.DAYTIME),  # day starts at 8:30 sharp
        ("2026-12-15T22:29:00-06:00", STANDARD, Rule.DAYTIME),
        ("2026-12-15T22:30:00-06:00", STANDARD, Rule.OVERNIGHT),  # night starts at 10:30 sharp
        ("2026-10-01T03:00:00-05:00", TWO_PIPE, Rule.TWO_PIPE_TRANSITION),
        ("2026-10-01T03:00:00-05:00", STANDARD, Rule.OVERNIGHT),  # transition is two-pipe only
        ("2026-12-15T12:00:00-06:00", TWO_PIPE, Rule.DAYTIME),  # two-pipe in winter: normal
        ("2026-07-01T12:00:00-05:00", STANDARD, None),  # out of season
    ],
)
def test_applicable_rule(when, system, expected):
    assert applicable_rule(reading(when, 70).taken_at, system) == expected


def test_required_minimums():
    assert required_minimum_f(Rule.DAYTIME) == 68
    assert required_minimum_f(Rule.OVERNIGHT) == 66
    assert required_minimum_f(Rule.TWO_PIPE_TRANSITION) == 64


def test_rule_descriptions_use_whole_degrees_and_letter_style_times():
    assert rule_description(Rule.DAYTIME) == "the daytime minimum of 68°F (8:30 AM to 10:30 PM)"
    assert rule_description(Rule.OVERNIGHT) == "the overnight minimum of 66°F (10:30 PM to 8:30 AM)"
    assert rule_description(Rule.TWO_PIPE_TRANSITION) == (
        "the two-pipe transition minimum of 64°F (all hours)"
    )


# --- find_violations ----------------------------------------------------------------


def test_empty_log_has_no_violations():
    result = find_violations([], STANDARD)
    assert result.readings_checked == 0
    assert result.readings_out_of_season == 0
    assert result.violations == []


def test_warm_log_has_no_violations():
    log = [reading("2026-12-15T12:00:00-06:00", 70), reading("2026-12-15T23:00:00-06:00", 67)]
    assert find_violations(log, STANDARD).violations == []


def test_exactly_the_minimum_is_legal():
    log = [reading("2026-12-15T12:00:00-06:00", 68), reading("2026-12-15T23:00:00-06:00", 66)]
    assert find_violations(log, STANDARD).violations == []


def test_consecutive_cold_readings_form_one_window():
    log = [
        reading("2026-12-15T12:00:00-06:00", 63),
        reading("2026-12-15T13:00:00-06:00", 61),
        reading("2026-12-15T14:00:00-06:00", 62),
    ]
    (window,) = find_violations(log, STANDARD).violations
    assert window.reading_count == 3
    assert window.lowest_f == 61
    assert window.required_min_f == 68


def test_a_legal_reading_ends_the_window():
    log = [
        reading("2026-12-15T12:00:00-06:00", 63),
        reading("2026-12-15T13:00:00-06:00", 69),  # heat came back
        reading("2026-12-15T14:00:00-06:00", 62),
    ]
    assert len(find_violations(log, STANDARD).violations) == 2


def test_cold_stretch_crossing_10_30_pm_splits_into_two_windows():
    log = [
        reading("2026-12-15T21:30:00-06:00", 65),
        reading("2026-12-15T22:00:00-06:00", 64),
        reading("2026-12-15T23:00:00-06:00", 63),
        reading("2026-12-16T00:00:00-06:00", 67),  # legal overnight
    ]
    day_window, night_window = find_violations(log, STANDARD).violations
    assert (day_window.required_min_f, day_window.reading_count) == (68, 2)
    assert (night_window.required_min_f, night_window.reading_count) == (66, 1)


def test_out_of_season_readings_are_counted_and_skipped():
    log = [
        reading("2026-07-01T12:00:00-05:00", 50),  # summer: not a violation
        reading("2026-12-15T12:00:00-06:00", 70),
    ]
    result = find_violations(log, STANDARD)
    assert result.readings_checked == 2
    assert result.readings_out_of_season == 1
    assert result.violations == []


def test_out_of_season_gap_separates_windows():
    # Cold on 31 May and on 15 Sep must not merge into one summer-long violation.
    log = [
        reading("2027-05-31T12:00:00-05:00", 60),
        reading("2027-07-01T12:00:00-05:00", 60),
        reading("2027-09-15T12:00:00-05:00", 60),
    ]
    assert len(find_violations(log, STANDARD).violations) == 2


def test_unsorted_input_is_sorted_and_not_mutated():
    log = [reading("2026-12-15T14:00:00-06:00", 62), reading("2026-12-15T12:00:00-06:00", 63)]
    original = list(log)
    (window,) = find_violations(log, STANDARD).violations
    assert window.start.hour == 12
    assert log == original  # the caller's list is untouched


def test_two_pipe_transition_uses_64_at_all_hours():
    log = [
        reading("2026-10-01T12:00:00-05:00", 65),  # legal at 64, though below 68
        reading("2026-10-01T23:00:00-05:00", 63),  # below 64: violation
    ]
    (window,) = find_violations(log, TWO_PIPE).violations
    assert window.required_min_f == 64
    assert window.reading_count == 1


def test_a_long_gap_between_cold_readings_splits_the_window():
    log = [
        reading("2026-12-15T23:00:00-06:00", 65),
        reading("2026-12-16T08:00:00-06:00", 63),  # more than 2 hours later, should split
    ]
    windows = find_violations(log, STANDARD).violations
    assert len(windows) == 2
    assert windows[0].required_min_f == 66
    assert windows[0].reading_count == 1
    assert windows[1].required_min_f == 66
    assert windows[1].reading_count == 1


def test_a_gap_of_exactly_max_gap_keeps_one_window():
    first = reading("2026-12-15T23:00:00-06:00", 65)
    second = Reading(taken_at=first.taken_at + MAX_GAP, temp_f=63)

    windows = find_violations([first, second], STANDARD).violations

    assert len(windows) == 1
    assert windows[0].reading_count == 2
