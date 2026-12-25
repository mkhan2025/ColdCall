"""Tests for notice.py: the letter must contain the right facts and nothing else.

notice.py is pure (no network, no clock), so no faking is needed: build some made-up
violation windows, call build_notice, and check the text. All names are made up.

Learn the tools used here:
  - fixtures: https://docs.pytest.org/en/stable/how-to/fixtures.html
    ("What fixtures are" and "Requesting fixtures", 10 min)
  - pytest.raises: https://docs.pytest.org/en/stable/how-to/assert.html#assertions-about-expected-exceptions
"""

import pytest

from cold_case.models import Reading, TenantDetails, ViolationWindow
from cold_case.notice import build_notice


@pytest.fixture
def tenant() -> TenantDetails:
    """A made-up tenant. Any test that names `tenant` as an argument gets this."""
    return TenantDetails(
        tenant_name="Alex Example",
        address="1234 W Example Ave",
        unit="2B",
        landlord_name="Example Property Management",
    )


def window(required_min_f: float, *readings: tuple[str, float]) -> ViolationWindow:
    """Shortcut: window(66, ("2026-12-15T23:00:00-06:00", 60), ...)."""
    return ViolationWindow(
        required_min_f=required_min_f,
        readings=[Reading(taken_at=t, temp_f=f) for t, f in readings],
    )


# --- Worked example ------------------------------------------------------------------


def test_one_window_appears_in_the_letter_with_its_facts(tenant):
    # ARRANGE: one cold night, two readings below the 66°F overnight minimum.
    cold_night = window(
        66,
        ("2026-12-15T23:00:00-06:00", 62),
        ("2026-12-16T01:00:00-06:00", 60),
    )

    # ACT
    letter = build_notice([cold_night], tenant)

    # ASSERT: the facts from the log and the tenant are all there...
    assert "Example Property Management" in letter
    assert "Alex Example" in letter
    assert "Unit 2B" in letter
    assert "December 15, 2026, 11:00 PM to December 16, 2026, 1:00 AM" in letter
    assert "2 readings below the overnight minimum of 66°F" in letter
    assert "Lowest reading: 60°F" in letter
    # ...and the letter doesn't print floats like "60.0".
    assert ".0°F" not in letter


# --- Your turn ------------------------------------------------------------------------


def test_several_windows_each_get_their_own_line(tenant):
    # ARRANGE: a cold evening (daytime rule, 68°F) and then a cold night (overnight, 66°F).
    cold_evening = window(68, ("2026-12-15T21:00:00-06:00", 63))
    cold_night = window(66, ("2026-12-15T23:00:00-06:00", 61))

    # ACT
    letter = build_notice([cold_evening, cold_night], tenant)

    # ASSERT: both rules are described...
    assert "the daytime minimum of 68°F" in letter
    assert "the overnight minimum of 66°F" in letter
    # ...each on its own bullet line. splitlines() cuts the letter into a list of lines,
    # and we keep only the ones that start with "- ".
    bullets = [line for line in letter.splitlines() if line.startswith("- ")]
    assert len(bullets) == 2


def test_a_single_reading_says_1_reading_not_a_time_range(tenant):
    # ARRANGE: one window with just one reading in it.
    one_cold_reading = window(66, ("2026-12-15T23:00:00-06:00", 61))

    # ACT
    letter = build_notice([one_cold_reading], tenant)

    # ASSERT: find the bullet line (there's exactly one).
    (line,) = [line for line in letter.splitlines() if line.startswith("- ")]
    assert "1 reading below" in line
    # The time part is everything before the first ": ". It must be one moment, not a
    # range. (We can't check the whole line for " to ": the rule text itself says
    # "(10:30 PM to 8:30 AM)".)
    when = line.split(": ")[0]
    assert when == "- December 15, 2026, 11:00 PM"
    assert " to " not in when


def test_no_violations_means_no_letter(tenant):
    # Why refuse instead of returning an empty letter? A notice is a claim that the
    # heat was too low. With no violations, the log doesn't support that claim, so
    # any letter would over-claim. An error makes Claude tell the tenant why instead.
    with pytest.raises(ValueError, match="no violations"):
        build_notice([], tenant)


def test_spanish_is_refused_until_it_is_built(tenant):
    # Spanish comes in step 17. Until then, asking for it must fail clearly, not
    # quietly return an English letter. This test will change in step 17: tests
    # describe today's behaviour.
    cold_night = window(66, ("2026-12-15T23:00:00-06:00", 61))
    with pytest.raises(ValueError, match="Only English"):
        build_notice([cold_night], tenant, language="es")


# --- Optional tenant details ----------------------------------------------------------


def test_no_landlord_name_says_dear_landlord():
    # The tenant may not know who owns the building.
    tenant = TenantDetails(tenant_name="Alex Example", address="1234 W Example Ave")
    letter = build_notice([window(66, ("2026-12-15T23:00:00-06:00", 61))], tenant)

    assert "Dear Landlord," in letter
    assert "None" not in letter


def test_no_unit_leaves_out_the_unit(tenant):
    # Single-family homes have no unit number.
    no_unit = tenant.model_copy(update={"unit": None})
    letter = build_notice([window(66, ("2026-12-15T23:00:00-06:00", 61))], no_unit)

    assert "Unit" not in letter
    assert "None" not in letter


def test_a_311_request_number_is_cited_only_when_given(tenant):
    cold_night = window(66, ("2026-12-15T23:00:00-06:00", 61))
    reported = tenant.model_copy(update={"service_request_number": "SR26-01234567"})

    assert "311 request SR26-01234567" in build_notice([cold_night], reported)
    assert "311" not in build_notice([cold_night], tenant)
