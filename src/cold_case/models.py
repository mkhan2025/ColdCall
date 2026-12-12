"""Data models shared by the ordinance rules, the MCP tools and the tests.

Pydantic models are typed classes that validate their input when you create them.
If a tool receives `{"temp_f": "warm"}`, Pydantic raises a clear error before any
of our logic runs. The MCP SDK also turns these models into JSON Schema, which is
how Claude learns what shape of data each tool expects.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class HeatingSystem(StrEnum):
    """How the building is heated. Two-pipe buildings follow a different rule at the
    start and end of heat season (64°F at all hours)."""

    STANDARD = "standard"
    TWO_PIPE = "two_pipe"


class Reading(BaseModel):
    """One temperature reading from the tenant's log."""

    taken_at: datetime = Field(description="When the reading was taken, in Chicago local time.")
    temp_f: float = Field(description="Indoor temperature in degrees Fahrenheit.")

    # TODO(Minahil): Decide what counts as invalid input and add validation for it.
    #   - Should taken_at be required to include a timezone? (Hint: what goes wrong
    #     around the November daylight saving change if it doesn't?)
    #   - Should temp_f have a plausible range, e.g. Field(ge=..., le=...)?
    #     What would a reading of 680 most likely mean?
    #   Write down your reasoning; it is a good interview story.


class ViolationWindow(BaseModel):
    """A continuous stretch of time where readings were below the legal minimum."""

    start: datetime = Field(description="Time of the first reading below the minimum.")
    end: datetime = Field(description="Time of the last reading below the minimum.")
    required_min_f: float = Field(description="The legal minimum that applied, in °F.")
    lowest_f: float = Field(description="The coldest reading inside this window, in °F.")
    reading_count: int = Field(description="How many readings fall inside this window.")

    # TODO(Minahil): Is anything missing that the notice letter will need?
    #   Look at what draft_notice must say, and add only fields that come from
    #   the tenant's log (the project rule: letters contain only real facts).


class CheckLogResult(BaseModel):
    """What the check_log tool returns."""

    readings_checked: int
    readings_out_of_season: int = Field(
        description="Readings taken outside heat season (15 Sep to 1 Jun), which were skipped."
    )
    violations: list[ViolationWindow]
