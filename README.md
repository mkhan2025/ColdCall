# Cold Case

[![CI](https://github.com/mkhan2025/ColdCall/actions/workflows/ci.yml/badge.svg)](https://github.com/mkhan2025/ColdCall/actions/workflows/ci.yml)

Cold Case is an MCP server that helps Chicago tenants document a landlord who isn't providing legal heat. It gives Claude (or any MCP client) three tools: one checks a tenant's temperature log against the City's heat ordinance, one looks up a building's code violations in public City data, and one drafts the 24-hour notice a tenant sends their landlord.

> **Cold Case is not legal advice.** It helps you organize facts. For advice about your situation, call the Metropolitan Tenants Organization hotline at **(773) 292-4988** or visit [tenants-rights.org](https://www.tenants-rights.org/).


## What it does

| Tool | Input | Output |
|---|---|---|
| `check_log` | Temperature readings (time with UTC offset, °F) and the building's heating system | Violation windows: stretches of time below the legal minimum, plus how many readings were checked and how many fell outside heat season |
| `building_history` | A Chicago street address | Up to 50 code violations at that address from the City's [Building Violations](https://data.cityofchicago.org/d/22u3-xenr) dataset, newest first, each marked heat or not |
| `draft_notice` | Violation windows from `check_log` and the tenant's details | The text of a 24-hour notice letter, for the tenant to review, sign and send. Nothing is sent. |

A typical conversation: the tenant pastes their log, Claude calls `check_log`, optionally checks the building's history, then calls `draft_notice` with the windows it got back.

## How violations are decided

Plain, tested Python decides whether a reading is a violation. Claude never does. The server's instructions tell Claude to use `check_log` and not judge readings itself, and the letter template only accepts violation windows that `check_log` produced.

The rules in [`ordinance.py`](src/cold_case/ordinance.py) come from the [Chicago Heat Ordinance](https://chicago.gov/city/en/depts/bldgs/supp_info/chicago-heat-ordinance.html) (Municipal Code 14X-8-802) and a [Chicago Bar Association walkthrough](https://cbaatthebar.chicagobar.org/2026/09/08/heat-season-is-upon-us-walking-through-chicagos-heat-ordinance/):

- Heat season runs from 15 September to 1 June.
- From 8:30 AM to 10:30 PM, the minimum indoor temperature is 68°F. Overnight it's 66°F.
- Buildings with two-pipe steam systems get a 64°F minimum at all hours during the transition periods at the start and end of the season.

Where the sources leave room for interpretation, the code picks the reading that never over-claims, and a comment says why:

- **1 June is treated as outside the season.** Counting it could flag a reading the ordinance doesn't cover.
- **The two-pipe transition is calendar-only** (15 September to 15 October, and 1 May to the end of the season). The ordinance ties it to outdoor temperatures, which Cold Case doesn't have.
- **A gap of more than 2 hours between cold readings starts a new window.** Otherwise readings at 11 PM and 8 AM would become "cold all night" with nothing measured in between. Two hours lets someone who logs about once an hour miss one reading.
- **Heat violations are matched by code, not by words.** `CN132016`, `CN100001` and `CN100002` cite the heat ordinance. A search for "HEAT" would also match water heater permits.

The letter contains only facts from the tenant's log, the tenant's own details, and the minimums from `ordinance.py`. If the tenant doesn't know the landlord's name, it says "Dear Landlord". If the building has no unit numbers, it leaves the unit out. If the tenant already reported the problem to 311, it cites the request number.

## Setup

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.12 for you if you don't have it.

```bash
git clone https://github.com/mkhan2025/ColdCall.git cold-case
cd cold-case
uv sync
```

No API key is needed to run the server. A [Socrata app token](https://data.cityofchicago.org/profile/edit/developer_settings) is optional. Copy `.env.example` to `.env` if you add one, and never commit `.env`.

### Try it in the MCP Inspector

```bash
uv run mcp dev src/cold_case/server.py
```

This opens a browser page where you can call each tool by hand.

### Connect it to Claude Desktop

Add this to `claude_desktop_config.json`, with the full path to your clone:

```json
{
  "mcpServers": {
    "cold-case": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/cold-case", "run", "cold-case"]
    }
  }
}
```

Restart Claude Desktop, then ask it to check a temperature log.

## Tests

```bash
uv run pytest          # 78 tests
uv run ruff check      # lint
uv run ruff format     # format
```

The tests never touch the internet. `city_data` tests replace `httpx.get` with a fake, so they can pretend the City's portal is slow, down, or returning odd rows. Every name and address in the tests is made up.

GitHub Actions runs the lockfile check, `ruff format --check`, `ruff check` and `pytest` on every push and pull request. See [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

## Project layout

```
src/cold_case/
  server.py      The MCP server and its three tools. No rules live here.
  ordinance.py   Heat season, minimums, and grouping cold readings into windows
  city_data.py   Chicago Data Portal queries (Socrata/SoQL) and heat codes
  notice.py      The 24-hour notice template
  models.py      Pydantic models for every tool input and output
tests/           One test file per module
```

## Limitations

- **English letters only.** Asking for Spanish returns a clear error until it's built.
- **Addresses must match the City's format** after normalizing (for example "1234 W EXAMPLE ST"). A typo returns no violations, not an error.
- **The City's data can lag.** A recent inspection may not appear yet.
- **No outdoor temperatures**, so the two-pipe rule uses the calendar only (see above).
- `building_history` returns at most 50 violations, because Claude reads every one.

## What I learned

<!-- Minahil: this section is yours. The list below is a starting point. Rewrite it, cut what you don't care about, and add what surprised you. One honest detail beats five bullet points. Delete this comment when done. -->

I came to this as a PHP and JavaScript engineer, new to Python and MCP.

- **MCP**: hosts, clients and servers; tools vs. resources vs. prompts; tool annotations; testing a server in memory with `Client`. Built from the [MCP server tutorial](https://modelcontextprotocol.io/docs/2026-07-28/develop/build-server) and the [Python SDK](https://github.com/modelcontextprotocol/python-sdk).
- **Python tooling**: [uv](https://docs.astral.sh/uv/), `pyproject.toml`, lockfiles, the src layout, and [ruff](https://docs.astral.sh/ruff/).
- **Validated data**: [Pydantic models](https://docs.pydantic.dev/latest/concepts/models/), field constraints, validators, and optional fields with safe fallbacks.
- **Time is hard**: timezone-aware datetimes, why fixed offsets matter for comparisons, and [`timedelta`](https://docs.python.org/3/library/datetime.html#timedelta-objects).
- **Testing**: Arrange-Act-Assert, [fixtures](https://docs.pytest.org/en/stable/how-to/fixtures.html), [parametrize](https://docs.pytest.org/en/stable/how-to/parametrize.html), [monkeypatch](https://docs.pytest.org/en/stable/how-to/monkeypatch.html), boundary tests, red-then-green, and breaking the code on purpose to check that a test catches it.
- **Public data**: querying the Chicago Data Portal with [SoQL](https://dev.socrata.com/docs/quseries/), escaping user input so it can't change the query, and finding out that 311 data has no heat category, which is why Cold Case uses building violations instead.
- **CI**: [GitHub Actions](https://docs.github.com/en/actions/get-started/understand-github-actions), and pinning actions to exact versions so a moved tag can't change what runs.

## License

MIT
