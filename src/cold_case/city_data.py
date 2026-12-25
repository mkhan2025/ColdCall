"""Public City of Chicago data for one building, from the Chicago Data Portal.

The portal runs on Socrata: each dataset has a JSON endpoint queried with SoQL, a
SQL-like language passed as URL parameters ($select, $where, $order, $limit). No key
is needed; an app token only raises the rate limit.

This module only fetches records. It never decides what they mean.
"""

from datetime import datetime

import httpx

from cold_case.models import BuildingViolation

BASE_URL = "https://data.cityofchicago.org/resource"

# Checked on the portal, 2026-12-14. We don't use 311 data: it has no heat-specific
# request type, so heat complaints can't be told apart from other complaints.
BUILDING_VIOLATIONS_DATASET = "22u3-xenr"  # "Building Violations"

# Violation codes that mean "the apartment wasn't heated enough". Each one was checked
# on the portal (Dec 2026): its rows cite the heat ordinance, 13-196-410 (now 14X-8-802).
# We match codes, never words, so "WATER HEATER" violations don't count as heat.
HEAT_VIOLATION_CODES: frozenset[str] = frozenset(
    {
        "CN132016",  # HEAT UNIT ADEQUATELY (13-196-410)
        "CN100001",  # NO HEAT - RESIDENTIAL (13-196-410)
        "CN100002",  # INSUFFICIENT HEAT-RESIDENTIAL (13-196-410)
    }
)

TIMEOUT_SECONDS: float = 5.0
MAX_RECORDS: int = 50  # Claude reads every record, so keep this small.


class CityDataError(Exception):
    """The city's API could not be reached or returned an error."""


# Abbreviations the city uses in stored addresses ("1234 W EXAMPLE AVE").
DIRECTIONS = {"NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W"}
STREET_TYPES = {
    "STREET": "ST",
    "AVENUE": "AVE",
    "BOULEVARD": "BLVD",
    "ROAD": "RD",
    "DRIVE": "DR",
    "LANE": "LN",
    "COURT": "CT",
    "PLACE": "PL",
    "TERRACE": "TER",
    "CIRCLE": "CIR",
    "PARKWAY": "PKWY",
    "HIGHWAY": "HWY",
    "WAY": "WY",
    "ALLEY": "ALY",
    "SQUARE": "SQ",
    "TRAIL": "TRL",
    "CRESCENT": "CRES",
    "COMMONS": "CMNS",
    "GARDENS": "GDNS",
    "GROVE": "GRV",
    "HILL": "HL",
    "MEADOW": "MDW",
    "PARK": "PK",
    "RIDGE": "RDG",
    "SPRING": "SPG",
}


def normalize_address(address: str) -> str:
    """Convert a typed address to the city's stored format.

    "1234 West Example Avenue" -> "1234 W EXAMPLE AVE"

    Only whole words are replaced, and only in their usual position: the direction
    right after the house number, the street type at the end. So "WESTERN" and the
    "PARK" in "1234 W PARK AVENUE" are left alone.
    """
    words = address.upper().replace(".", "").replace(",", " ").split()
    if len(words) > 1:
        words[1] = DIRECTIONS.get(words[1], words[1])
    if len(words) > 2:
        words[-1] = STREET_TYPES.get(words[-1], words[-1])

    return " ".join(words)


def _soql_string(value: str) -> str:
    """Quote a value for use inside a SoQL $where clause.

    A quote inside the value is doubled, so an address like "O'Brien" can't end the
    string early and break (or change) the query.

    "1234 W EXAMPLE AVE" -> "'1234 W EXAMPLE AVE'"
    "1 O'BRIEN ST"       -> "'1 O''BRIEN ST'"
    """
    escaped = value.replace("'", "''")
    return f"'{escaped}'"


def _query(dataset: str, params: dict[str, str]) -> list[dict]:
    """Run one SoQL query against a dataset and return its rows.

    Raises CityDataError if the portal is slow, down, or returns an error.
    """
    url = f"{BASE_URL}/{dataset}.json"
    try:
        response = httpx.get(url, params=params, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()  # a 404 or 500 must not be mistaken for data
    except httpx.TimeoutException as error:
        raise CityDataError(
            "The City of Chicago data portal is taking too long to answer. Try again later."
        ) from error
    except httpx.HTTPError as error:
        # No internet, portal down, or an error reply.
        raise CityDataError(
            "The City of Chicago data portal is unavailable right now. Try again later."
        ) from error
    return response.json()  # a list of rows, one dict each


def fetch_violations(address: str) -> list[dict]:
    """Building code violations at this address, newest first.

    Returns all violations, not only heat ones, since other problems also show how the
    building is kept. Heat ones include CN132016 ("HEAT UNIT ADEQUATELY").
    """
    params = {
        "$select": (
            "violation_date, violation_code, violation_status, violation_description, "
            "inspection_category, violation_ordinance, violation_inspector_comments"
        ),
        "$where": f"address = {_soql_string(normalize_address(address))}",
        "$order": "violation_date DESC",
        "$limit": str(MAX_RECORDS),
    }
    return _query(BUILDING_VIOLATIONS_DATASET, params)


def to_building_violation(row: dict) -> BuildingViolation:
    """Turn one raw row from the city into a BuildingViolation.

    A raw row looks like:
        {"violation_date": "2026-12-10T00:00:00.000", "violation_code": "CN132016",
         "violation_status": "OPEN", "violation_description": "HEAT UNIT ADEQUATELY"}
    """
    # A violation without a date is useless as evidence, so a missing date raises
    # KeyError. Other fields can be missing: we fill "" (or None for comments).
    violation_date = datetime.fromisoformat(row["violation_date"]).date()
    violation_code = row.get("violation_code", "")
    is_heat = violation_code in HEAT_VIOLATION_CODES

    return BuildingViolation(
        violation_date=violation_date,
        code=violation_code,
        status=row.get("violation_status", ""),
        description=row.get("violation_description", ""),
        is_heat=is_heat,
        inspection_category=row.get("inspection_category", ""),
        ordinance=row.get("violation_ordinance", ""),
        inspector_comments=row.get("violation_inspector_comments"),
    )
