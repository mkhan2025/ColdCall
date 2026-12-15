"""Data models shared by the ordinance rules, the MCP tools and the tests.

Pydantic models are typed classes that validate their input when you create them.
If a tool receives `{"temp_f": "warm"}`, Pydantic raises a clear error before any
of our logic runs. The MCP SDK also turns these models into JSON Schema, which is
how Claude learns what shape of data each tool expects.
"""

from datetime import datetime, timezone
from enum import StrEnum
from typing import Self
from zoneinfo import ZoneInfo

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

CHICAGO = ZoneInfo("America/Chicago")


class HeatingSystem(StrEnum):
    """How the building is heated. Two-pipe buildings follow a different rule at the
    start and end of heat season (64°F at all hours)."""

    STANDARD = "standard"
    TWO_PIPE = "two_pipe"


class Reading(BaseModel):
    """One temperature reading from the tenant's log."""

    # A UTC offset is required: without one, 1:30 AM on the November "fall back" day
    # names two different moments an hour apart. Any offset is accepted (an aware
    # datetime is an exact instant) and converted to Chicago time, because the
    # ordinance's day/night thresholds depend on Chicago wall-clock time.
    taken_at: AwareDatetime = Field(
        description=(
            "When the reading was taken, including its UTC offset, "
            "e.g. 2026-11-01T01:30:00-06:00. Stored in Chicago local time."
        )
    )
    # The floor is deliberately loose: cold readings are the evidence, and an unheated
    # Chicago apartment can drop below freezing. The ceiling catches typos like 680
    # (meant 68.0) while still allowing a real summer heat-wave reading.
    temp_f: float = Field(
        ge=-30,
        le=120,
        description="Indoor temperature in degrees Fahrenheit (-30 to 120).",
    )

    @field_validator("taken_at")
    @classmethod
    def _to_chicago_time(cls, value: datetime) -> datetime:
        # Store Chicago wall-clock time with a fixed offset (-05:00 or -06:00), not
        # ZoneInfo: Python compares and subtracts two ZoneInfo datetimes by wall clock,
        # so the two 1:30 AMs on fall-back night would compare equal.
        local = value.astimezone(CHICAGO)
        return local.astimezone(timezone(local.utcoffset()))


class ViolationWindow(BaseModel):
    """A continuous stretch of time where readings were below the legal minimum.

    The window holds the tenant's actual readings, and everything else (start, end,
    lowest, count) is calculated from them. So every number a notice letter quotes
    traces back to a line in the log and can't disagree with it.

    One window has one legal minimum: the rule code should start a new window when
    the minimum changes (at 8:30 AM and 10:30 PM).
    """

    readings: list[Reading] = Field(
        min_length=1,
        description="The readings below the minimum, oldest first. The letter quotes these.",
    )
    required_min_f: float = Field(description="The legal minimum that applied, in °F.")

    @field_validator("readings")
    @classmethod
    def _sort_oldest_first(cls, readings: list[Reading]) -> list[Reading]:
        return sorted(readings, key=lambda reading: reading.taken_at)

    @model_validator(mode="after")
    def _every_reading_is_a_violation(self) -> Self:
        for reading in self.readings:
            if reading.temp_f >= self.required_min_f:
                raise ValueError(
                    f"Reading at {reading.taken_at} ({reading.temp_f}°F) is not below "
                    f"the {self.required_min_f}°F minimum, so it can't be in a violation."
                )
        return self

    @computed_field(description="Time of the first reading below the minimum.")
    @property
    def start(self) -> datetime:
        return self.readings[0].taken_at

    @computed_field(description="Time of the last reading below the minimum.")
    @property
    def end(self) -> datetime:
        return self.readings[-1].taken_at

    @computed_field(description="The coldest reading inside this window, in °F.")
    @property
    def lowest_f(self) -> float:
        return min(reading.temp_f for reading in self.readings)

    @computed_field(description="How many readings fall inside this window.")
    @property
    def reading_count(self) -> int:
        return len(self.readings)


class CheckLogResult(BaseModel):
    """What the check_log tool returns."""

    readings_checked: int = Field(ge=0, description="How many readings the log contained.")
    readings_out_of_season: int = Field(
        ge=0,
        description="Readings taken outside heat season (15 Sep to 1 Jun), which were skipped.",
    )
    violations: list[ViolationWindow] = Field(
        description="Stretches of time below the legal minimum, oldest first. Empty if none."
    )


# --- Tool inputs and outputs for building_history and draft_notice ------------------


class BuildingHistory(BaseModel):
    """What the building_history tool returns: city records for one address."""

    address: str = Field(description="The address as it was searched.")
    # No 311 complaints: that data can't tell heat complaints from other ones.
    # TODO(Minahil): Replace list[dict] with a small BuildingViolation model.
    violations: list[dict] = Field(description="Building code violations at this address.")


class TenantDetails(BaseModel):
    """Facts the tenant provides for a notice letter. Never made up by Claude."""

    # TODO(Minahil): Decide which fields are optional (unit? a 311 request number?).
    tenant_name: str = Field(description="The tenant's full name, as it should be signed.")
    address: str = Field(description="The building's street address.")
    unit: str = Field(description="The apartment or unit number.")
    landlord_name: str = Field(description="The landlord's or management company's name.")
