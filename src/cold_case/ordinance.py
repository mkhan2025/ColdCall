"""Chicago's heat ordinance, as plain, tested Python.

This is the only module that decides whether a reading is legal. Claude never makes
that call: it calls check_log, which calls these functions. The module is pure (no
network, files or clock), so the same input always gives the same answer.

Sources:
  - City of Chicago, "Chicago Heat Ordinance" page (plain-English summary).
  - Municipal Code of Chicago, Title 14X, Chapter 14X-8 (the legal text).

Cold Case is not legal advice. Where the sources are unclear, the code takes the reading
that never over-claims a violation, and a comment says so.
"""

from datetime import date, datetime, time, timedelta
from enum import StrEnum

from cold_case.models import (
    CheckLogResult,
    HeatingSystem,
    Reading,
    ViolationWindow,
)

# A calendar day with no year, e.g. (9, 15) for 15 September.
type MonthDay = tuple[int, int]

# --- Heat season ---------------------------------------------------------------------
HEAT_SEASON_FIRST_DAY: MonthDay = (9, 15)  # City page: 15 Sep
HEAT_SEASON_END_DAY: MonthDay = (6, 1)  # City page: "until June 1"
# Unverified: one source says "through June 1". Excluding 1 June never over-claims.
HEAT_SEASON_INCLUDES_END_DAY: bool = False

# --- Daytime and overnight (Chicago wall-clock time) ---------------------------------
# The sources don't say which rule applies at the exact boundary minute.
# We use day = [8:30, 22:30) and night = [22:30, 8:30).
DAYTIME_START: time = time(8, 30)  # City page: 8:30 AM
DAYTIME_END: time = time(22, 30)  # City page: 10:30 PM

# Overnight is everything outside daytime, so it is derived, not repeated.
NIGHTTIME_START: time = DAYTIME_END
NIGHTTIME_END: time = DAYTIME_START

# --- Minimums (°F) -------------------------------------------------------------------
DAYTIME_MIN_F: float = 68.0  # City page
OVERNIGHT_MIN_F: float = 66.0  # City page
TWO_PIPE_TRANSITION_MIN_F: float = 64.0  # City page: two-pipe buildings, all hours

# --- Two-pipe transition windows (calendar dates only) -------------------------------
# The real windows depend on outdoor temperature, which Cold Case doesn't know, so we
# use the widest window the calendar allows. 64°F is the most lenient minimum, so a
# wider window can only remove claimed violations, never add one.
# Fall: ends at the first night below 45°F outside or on 15 Oct, whichever is first.
TWO_PIPE_FALL_FIRST_DAY: MonthDay = HEAT_SEASON_FIRST_DAY
TWO_PIPE_FALL_LAST_DAY: MonthDay = (10, 15)
# Spring: starts on the first May day above 75°F outside, so 1 May at the earliest.
TWO_PIPE_SPRING_FIRST_DAY: MonthDay = (5, 1)


# --- Evidence gaps -------------------------------------------------------------------
# Longest gap between two cold readings that still counts as one cold stretch.
# 2 hours: hourly readings with one missed still join, but a letter never claims a
# long stretch (say 11 PM to 8 AM) that no reading shows.
MAX_GAP: timedelta = timedelta(hours=2)


class Rule(StrEnum):
    """Which part of the ordinance applies to a moment in time."""

    DAYTIME = "daytime"
    OVERNIGHT = "overnight"
    TWO_PIPE_TRANSITION = "two_pipe_transition"


MINIMUMS_F: dict[Rule, float] = {
    Rule.DAYTIME: DAYTIME_MIN_F,
    Rule.OVERNIGHT: OVERNIGHT_MIN_F,
    Rule.TWO_PIPE_TRANSITION: TWO_PIPE_TRANSITION_MIN_F,
}


def is_heat_season(day: date) -> bool:
    """Return True if the ordinance applies on this calendar day.

    The season wraps around New Year: it is every day on or after 15 September, or
    before 1 June. 1 June itself follows HEAT_SEASON_INCLUDES_END_DAY.
    """
    md = (day.month, day.day)
    if md == HEAT_SEASON_END_DAY:
        return HEAT_SEASON_INCLUDES_END_DAY
    return md >= HEAT_SEASON_FIRST_DAY or md < HEAT_SEASON_END_DAY


def is_two_pipe_transition(day: date) -> bool:
    """Return True if a two-pipe building is on the 64°F all-hours rule on this day.

    Uses calendar dates only (15 Sep to 15 Oct, and 1 May to the end of the season).
    See the constants above for why this never over-claims.
    """
    md = (day.month, day.day)
    if TWO_PIPE_FALL_FIRST_DAY <= md <= TWO_PIPE_FALL_LAST_DAY:
        return True
    # The range keeps autumn dates out; is_heat_season() handles 1 June.
    in_spring_range = TWO_PIPE_SPRING_FIRST_DAY <= md <= HEAT_SEASON_END_DAY
    return in_spring_range and is_heat_season(day)


def applicable_rule(when: datetime, heating_system: HeatingSystem) -> Rule | None:
    """Return the rule in force at this moment, or None outside heat season.

    `when` must already be in Chicago time (Reading converts it). Two-pipe buildings
    follow the normal day and night rules outside the transition windows.
    """
    if not is_heat_season(when.date()):
        return None
    if heating_system == HeatingSystem.TWO_PIPE and is_two_pipe_transition(when.date()):
        return Rule.TWO_PIPE_TRANSITION
    if DAYTIME_START <= when.time() < DAYTIME_END:
        return Rule.DAYTIME
    return Rule.OVERNIGHT


def required_minimum_f(rule: Rule) -> float:
    """Return the legal minimum indoor temperature, in °F, for a rule."""
    return MINIMUMS_F[rule]


def rule_description(rule: Rule) -> str:
    """Return the words a notice letter uses for a rule.

    Built from the constants, so the words can never disagree with the rule.
    Example: "the overnight minimum of 66°F (10:30 PM to 8:30 AM)".
    """
    if rule == Rule.DAYTIME:
        hours = f"{_clock(DAYTIME_START)} to {_clock(DAYTIME_END)}"
        return f"the daytime minimum of {DAYTIME_MIN_F:g}°F ({hours})"
    if rule == Rule.OVERNIGHT:
        hours = f"{_clock(NIGHTTIME_START)} to {_clock(NIGHTTIME_END)}"
        return f"the overnight minimum of {OVERNIGHT_MIN_F:g}°F ({hours})"
    if rule == Rule.TWO_PIPE_TRANSITION:
        return f"the two-pipe transition minimum of {TWO_PIPE_TRANSITION_MIN_F:g}°F (all hours)"
    raise ValueError(f"Unknown rule: {rule!r}")


def _clock(t: time) -> str:
    """Format a time the way a letter would, e.g. "8:30 AM"."""
    # Not strftime("%-I"): that flag doesn't exist on Windows.
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def find_violations(readings: list[Reading], heating_system: HeatingSystem) -> CheckLogResult:
    """Check a tenant's log and group the cold readings into violation windows.

    This is the core of Cold Case; check_log is a thin wrapper around it.

    Readings are checked oldest first. Out-of-season readings are counted and skipped.
    A reading below its rule's minimum is a violation, and consecutive violations form
    one window. A window closes when a legal or out-of-season reading arrives, or when
    the rule changes (e.g. at 10:30 PM), so each window has exactly one minimum. An
    empty log returns no windows. The caller's list is not changed.

    Cold readings more than MAX_GAP apart start a new window, so a gap with no
    readings is never counted as part of a cold stretch.
    """
    ordered = sorted(readings, key=lambda r: r.taken_at)
    count = 0
    windows: list[ViolationWindow] = []

    # The window being built: the cold readings so far, and the rule they share.
    current: list[Reading] = []
    current_rule: Rule | None = None

    def close_window() -> None:
        # Save the open stretch of cold readings as a window, then start fresh.
        nonlocal current, current_rule
        if current and current_rule is not None:
            windows.append(
                ViolationWindow(readings=current, required_min_f=required_minimum_f(current_rule))
            )
        current = []
        current_rule = None

    for reading in ordered:
        rule = applicable_rule(reading.taken_at, heating_system)
        if rule is None:
            # Out of season. This also ends any cold stretch, so a cold 31 May and a
            # cold 16 Sep don't merge into one summer-long window.
            count += 1
            close_window()
            continue
        if reading.temp_f < required_minimum_f(rule):
            # Too long since the last cold reading: there's no evidence for the hours
            # in between, so end the stretch. This reading starts a new one.
            if current and reading.taken_at - current[-1].taken_at > MAX_GAP:
                close_window()
            # A new rule means a new minimum, so it starts a new window.
            if rule != current_rule:
                close_window()
                current_rule = rule
            current.append(reading)
        else:
            close_window()

    # The log may end mid-stretch.
    close_window()

    return CheckLogResult(
        readings_checked=len(readings),
        readings_out_of_season=count,
        violations=windows,
    )
