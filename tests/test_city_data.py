"""Tests for city_data.py, with the city's API faked.

These tests never touch the internet. `monkeypatch` swaps `httpx.get` for a small
fake function for the length of one test, so every test is fast, gives the same
answer every time, and can pretend the city is down. All addresses are made up.

Learn the tools used here:
  - pytest basics (test functions, assert): https://docs.pytest.org/en/stable/getting-started.html
    ("Create your first test" and "Assert that a certain exception is raised", 10 min)
  - monkeypatch: https://docs.pytest.org/en/stable/how-to/monkeypatch.html
    ("Monkeypatching functions", 10 min)
  - pytest.raises: https://docs.pytest.org/en/stable/how-to/assert.html#assertions-about-expected-exceptions
    (5 min)
  - parametrize: https://docs.pytest.org/en/stable/how-to/parametrize.html (5 min)
"""

from datetime import date

import httpx
import pytest

from cold_case import city_data
from cold_case.city_data import (
    CityDataError,
    fetch_violations,
    normalize_address,
)

FAKE_URL = "https://data.cityofchicago.org/resource/fake.json"


def fake_response(status_code: int, rows: list[dict] | None = None) -> httpx.Response:
    """Build the kind of object httpx.get returns, without any network call."""
    return httpx.Response(status_code, json=rows or [], request=httpx.Request("GET", FAKE_URL))


# --- Worked example: read this one closely, then copy its shape ----------------------


def test_fetch_violations_returns_the_rows_the_city_sends(monkeypatch):
    # ARRANGE: set up the world the test needs.
    # One made-up row, shaped like the real dataset's rows.
    rows = [
        {
            "violation_date": "2026-12-10T00:00:00.000",
            "violation_code": "CN132016",
            "violation_status": "OPEN",
            "violation_description": "HEAT UNIT ADEQUATELY",
        }
    ]
    calls = []  # the fake writes down what it was asked, so we can check it later

    def fake_get(url, params, timeout):
        calls.append({"url": url, "params": params, "timeout": timeout})
        return fake_response(200, rows)

    # Swap the real httpx.get for our fake, only for this test.
    monkeypatch.setattr(city_data.httpx, "get", fake_get)

    # ACT: run the one thing being tested.
    result = fetch_violations("1234 West Example Avenue")

    # ASSERT: check what happened.
    assert result == rows
    (call,) = calls  # exactly one HTTP call was made
    assert call["url"].endswith("/22u3-xenr.json")
    # The address was normalized and quoted before it went into the query.
    assert call["params"]["$where"] == "address = '1234 W EXAMPLE AVE'"
    assert call["timeout"] == city_data.TIMEOUT_SECONDS


# --- Your turn ------------------------------------------------------------------------


def test_timeout_becomes_a_friendly_city_data_error(monkeypatch):
    def fake_get(url, params, timeout):
        raise httpx.TimeoutException("too slow")

    monkeypatch.setattr(city_data.httpx, "get", fake_get)
    with pytest.raises(CityDataError, match="too long"):
        fetch_violations("1234 West Example Avenue")


def test_server_error_becomes_a_friendly_city_data_error(monkeypatch):
    def fake_get(url, params, timeout):
        return fake_response(500)

    monkeypatch.setattr(city_data.httpx, "get", fake_get)
    with pytest.raises(CityDataError, match="unavailable"):
        fetch_violations("1234 West Example Avenue")


def test_an_apostrophe_in_the_address_cannot_break_the_query(monkeypatch):
    calls = []

    def fake_get(url, params, timeout):
        calls.append(params)
        return fake_response(200, [])

    monkeypatch.setattr(city_data.httpx, "get", fake_get)
    fetch_violations("1 O'Brien St")
    (call,) = calls
    assert call["$where"] == "address = '1 O''BRIEN ST'"


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("1234 West Example Avenue", "1234 W EXAMPLE AVE"),
        # Punctuation and extra spaces are cleaned up.
        ("1234  w. example ave.,", "1234 W EXAMPLE AVE"),
        # A street named West keeps "WEST": only the word after the number is a direction.
        ("1234 N West End Avenue", "1234 N WEST END AVE"),
        # "Western" only starts like "West", so it isn't touched.
        ("1234 S Western Ave", "1234 S WESTERN AVE"),
        # "Park" is part of the name here, not the street type.
        ("1234 W Park Avenue", "1234 W PARK AVE"),
    ],
)
def test_normalize_address(typed, expected):
    assert normalize_address(typed) == expected


# --- Heat codes and BuildingViolation ----------------------------------------------

# A made-up row in the shape the city sends. Tests copy it and change one field.
HEAT_ROW = {
    "violation_date": "2026-12-10T00:00:00.000",
    "violation_code": "CN132016",
    "violation_status": "OPEN",
    "violation_description": "HEAT UNIT ADEQUATELY",
    "inspection_category": "COMPLAINT",
    "violation_ordinance": "Heat unit adequately. (13-196-410)",
    "violation_inspector_comments": "NO HEAT IN UNIT 2.",
}


def test_heat_codes_are_chosen():
    # Guards against someone emptying the set or dropping a code by accident.
    assert city_data.HEAT_VIOLATION_CODES == {"CN132016", "CN100001", "CN100002"}


def test_a_raw_row_becomes_a_building_violation():
    violation = city_data.to_building_violation(HEAT_ROW)

    assert violation.violation_date == date(2026, 12, 10)  # a date, not text
    assert violation.code == "CN132016"
    assert violation.is_heat is True
    assert violation.inspection_category == "COMPLAINT"
    assert violation.inspector_comments == "NO HEAT IN UNIT 2."


def test_a_water_heater_violation_is_not_heat():
    # "HEATER" is in the description, but BR1052 isn't a heat code. Codes, not words.
    row = {**HEAT_ROW, "violation_code": "BR1052", "violation_description": "WATER HEATER PERMIT"}

    assert city_data.to_building_violation(row).is_heat is False


def test_missing_fields_get_defaults():
    # The city sometimes leaves fields out. We fill defaults instead of crashing.
    row = {"violation_date": "2026-12-10T00:00:00.000", "violation_code": "CN100001"}

    violation = city_data.to_building_violation(row)

    assert violation.status == ""
    assert violation.inspector_comments is None
    assert violation.is_heat is True
