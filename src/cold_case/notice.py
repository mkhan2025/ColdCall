"""The 24-hour notice letter to the landlord, built from a fixed template.

Every date, time and temperature comes from the violation windows (the tenant's log),
and every legal minimum from ordinance.py. Nothing is made up and nothing is sent: the
tenant reviews, signs and sends it. Pure module: no network, files or clock.
"""

from datetime import datetime

from cold_case.models import TenantDetails, ViolationWindow
from cold_case.ordinance import MINIMUMS_F, Rule, rule_description

# The date is blank on purpose: the tenant writes the day they actually send it.
TEMPLATE_EN = """\
Date: ____________

To: {landlord_name}
From: {tenant_name}, {address}, Unit {unit}

Re: 24-hour notice of inadequate heat

Dear {landlord_name},

I am writing to notify you that my apartment at {address}, Unit {unit}, has not been
heated to the minimum temperatures required by the Chicago Heat Ordinance. My
temperature log shows the following:

{violation_lines}

Please restore adequate heat within 24 hours of receiving this notice.

Sincerely,

{tenant_name}
Signature: ____________
"""


def build_notice(
    violations: list[ViolationWindow], tenant: TenantDetails, language: str = "en"
) -> str:
    """Return the letter as plain text, ready for the tenant to review and sign."""
    if language != "en":
        raise ValueError("Only English letters are available for now. Spanish is coming.")
    if not violations:
        # A notice with no violations would claim a problem the log doesn't show.
        raise ValueError("There are no violations to report, so there's no notice to draft.")

    violation_lines = "\n".join(_describe_window(window) for window in violations)

    return TEMPLATE_EN.format(
        landlord_name=tenant.landlord_name,
        tenant_name=tenant.tenant_name,
        address=tenant.address,
        unit=tenant.unit,
        violation_lines=violation_lines,
    )


def _describe_window(window: ViolationWindow) -> str:
    """One bullet line for the letter, e.g.

    "- December 1, 2026, 9:00 PM to 10:00 PM: 2 readings below the daytime minimum of
      68°F (8:30 AM to 10:30 PM). Lowest reading: 60°F."
    """
    rule = _rule_for(window)
    if window.reading_count == 1:
        when = _date_and_time(window.start)
        readings = "1 reading"
    else:
        when = f"{_date_and_time(window.start)} to {_date_and_time(window.end)}"
        readings = f"{window.reading_count} readings"
    return (
        f"- {when}: {readings} below {rule_description(rule)}. "
        f"Lowest reading: {window.lowest_f:g}°F."
    )


def _rule_for(window: ViolationWindow) -> Rule:
    """Find the rule from the window's minimum (each rule's minimum is unique)."""
    for rule, minimum in MINIMUMS_F.items():
        if minimum == window.required_min_f:
            return rule
    raise ValueError(f"No rule has a minimum of {window.required_min_f}°F.")


def _date_and_time(moment: datetime) -> str:
    """Format a moment the way a letter would, e.g. "December 1, 2026, 9:00 PM"."""
    hour = moment.hour % 12 or 12  # 0 -> 12 (midnight), 13 -> 1 (1 PM)
    am_pm = "AM" if moment.hour < 12 else "PM"
    return f"{moment:%B} {moment.day}, {moment.year}, {hour}:{moment.minute:02d} {am_pm}"
