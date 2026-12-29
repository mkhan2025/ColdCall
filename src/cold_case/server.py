"""The Cold Case MCP server: the three tools Claude can call.

Each tool is a thin wrapper: Pydantic checks the input, tested code in another module
does the work, and the tool returns the result. No rules live here.

Try it in the MCP Inspector:
    uv run mcp dev src/cold_case/server.py
"""

from typing import Literal

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from cold_case.city_data import fetch_violations, to_building_violation
from cold_case.models import (
    BuildingHistory,
    CheckLogResult,
    HeatingSystem,
    Reading,
    TenantDetails,
    ViolationWindow,
)
from cold_case.notice import build_notice
from cold_case.ordinance import find_violations

# Sent to the client on connect: Claude's ground rules for the whole server.
mcp = MCPServer(
    name="cold-case",
    instructions=(
        "Tools for Chicago tenants documenting heat ordinance violations. "
        "Always use check_log to decide whether readings are violations; never judge "
        "them yourself. Letters may only contain facts from the tenant's log, the "
        "tenant's own details, or city data. Cold Case is not legal advice."
    ),
)

# Read-only tools change nothing, so clients may skip the permission prompt.
READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


@mcp.tool(annotations=READ_ONLY)
def check_log(
    readings: list[Reading],
    heating_system: HeatingSystem = HeatingSystem.STANDARD,
) -> CheckLogResult:
    """Check a tenant's temperature log against Chicago's heat ordinance.

    Returns the stretches of time when the apartment was below the legal minimum,
    grouped into violation windows, plus how many readings were checked and how many
    fell outside heat season (15 September to 1 June).

    Args:
        readings: Temperature readings, each with a time that includes its UTC offset
            (for example 2026-12-15T23:00:00-06:00) and a temperature in °F.
        heating_system: "two_pipe" if the building has a two-pipe heating and cooling system,
            otherwise "standard". Ask the tenant if you don't know.
    """
    return find_violations(readings, heating_system)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def building_history(address: str) -> BuildingHistory:
    """Look up a Chicago building's code violations, newest first.

    Uses public City of Chicago data. Results support a tenant's notice by showing
    whether the building has a history of problems, including heat (code CN132016,
    "HEAT UNIT ADEQUATELY").

    Args:
        address: Only the street address, without city or ZIP, e.g. "1234 W Example St".
    """
    # If the portal is down, CityDataError's message reaches Claude as a tool error.
    rows = fetch_violations(address)
    violations = [to_building_violation(row) for row in rows]
    return BuildingHistory(address=address, violations=violations)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def draft_notice(
    violations: list[ViolationWindow],
    tenant: TenantDetails,
    language: Literal["en", "es"] = "en",
) -> str:
    """Draft the 24-hour notice to the landlord about missing heat.

    Uses only the violations from check_log and the details the tenant gave. Returns
    the letter as plain text for the tenant to review, sign and send. It does not send
    anything.

    Args:
        violations: The violation windows returned by check_log.
        tenant: The tenant's name, address, unit and landlord name.
        language: "en" for English or "es" for Spanish.
    """
    # build_notice raises a clear error for Spanish (not built yet) or no violations.
    return build_notice(violations, tenant, language)


def main() -> None:
    """Start the server over stdio, the transport Claude Desktop uses."""
    mcp.run()


if __name__ == "__main__":
    main()
