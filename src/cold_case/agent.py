"""Cold Case agent: Claude plus our own MCP tools, in one loop.

Run it (reads ANTHROPIC_API_KEY from .env, which git ignores):
    uv run --env-file .env python -m cold_case.agent "your message here"

The agent loop:
1. Send Claude the tenant's message and the list of our tools.
2. Claude either answers (stop_reason "end_turn") or asks for tools ("tool_use").
3. Run each requested tool on our MCP server and send the results back.
4. Repeat until Claude answers, or give up after MAX_TURNS.

Claude never decides whether a reading is a violation. check_log does that in tested
Python code; Claude explains the result and drafts letters from what the tools return.
"""

import json
import sys

import anthropic
import anyio
from mcp import Client

from cold_case.server import mcp

MODEL = "claude-opus-5-6"
# Safety stop: a confused loop can't keep calling tools (and billing) forever.
MAX_TURNS = 8

# Claude's ground rules. Violations are decided by check_log, never by Claude.
SYSTEM_PROMPT = """\
You help Chicago tenants document heat ordinance violations. The person you're
talking to is a tenant, not a lawyer, and may be cold and stressed. Use plain,
calm words and keep replies short.

Never decide yourself whether a reading is a violation. Always call check_log
first, and report only what it returns.

If a fact is missing, ask for it instead of guessing: the year of a reading, its
time zone or UTC offset, or whether the building has a two-pipe heating and cooling system.

Letters may contain only facts the tenant gave you, results from the tools, or
city data. Never add a date, temperature or detail that didn't come from one of
those.

You are not a lawyer, and Cold Case is not legal advice. For legal questions or
help with next steps, point the tenant to the Metropolitan Tenants Organization:
(773) 292-4988.
"""

# Example message with made-up details only. Never put a real tenant's data here.
SAMPLE_MESSAGE = (
    "My apartment has been freezing. I live at 1234 W Example Ave, Chicago. "
    "My thermometer said 61F at 11pm on Dec 15 2026, 60F at 1am on Dec 16, "
    "and 64F at 9am on Dec 16. Is that a violation? If it is, write a notice "
    "to my landlord. My name is Test Tenant."
)


def to_claude_tools(mcp_tools) -> list[dict]:
    """Convert the MCP server's tool list into the shape the Claude API expects."""
    return [
        {"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
        for t in mcp_tools
    ]


async def run_tool(session: Client, block) -> dict:
    """Run one tool_use block on our MCP server and wrap the answer as a tool_result."""
    result = await session.call_tool(block.name, block.input)
    if result.structured_content is not None:
        text = json.dumps(result.structured_content)
    else:
        text = "\n".join(c.text for c in result.content if c.type == "text")
    return {
        "type": "tool_result",
        "tool_use_id": block.id,  # must match the id of the tool_use block
        "content": text,
        "is_error": bool(result.is_error),  # Claude can read the error and retry
    }


async def ask_claude(client: anthropic.AsyncAnthropic, tools: list[dict], messages: list):
    """One request to the Claude API. Thinking is adaptive by default on this model."""
    return await client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        tools=tools,
        messages=messages,
        output_config={"effort": "medium"},
        # If a safety check declines the request, the API retries on a fallback model.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )


def final_text(response) -> str:
    """Join the text blocks of Claude's last reply."""
    return "\n".join(b.text for b in response.content if b.type == "text")


async def run_agent(messages: list) -> str:
    """Run the agent on the conversation so far and return Claude's reply.

    `messages` is updated in place with every turn, Claude's final reply included,
    so the caller can add the next user message and call this again.
    """
    client = anthropic.AsyncAnthropic()  # reads ANTHROPIC_API_KEY from the environment

    async with Client(mcp) as session:  # our real server, in memory
        tools = to_claude_tools((await session.list_tools()).tools)

        for _ in range(MAX_TURNS):
            response = await ask_claude(client, tools, messages)
            # Claude is done: return its answer.
            if response.stop_reason == "end_turn":
                # Save Claude's reply so the next turn knows what it said.
                messages.append({"role": "assistant", "content": response.content})
                return final_text(response)
            # Any other stop (max_tokens, refusal) can leave half-written tool calls,
            # so never run them.
            if response.stop_reason != "tool_use":
                raise RuntimeError(f"Unexpected stop reason: {response.stop_reason!r}")

            # Keep Claude's whole turn, tool_use blocks included, in the history.
            messages.append({"role": "assistant", "content": response.content})

            # Run every tool Claude asked for, then send all results back in ONE
            # user message so Claude keeps making parallel calls when it can.
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    print(f"[tool] {block.name}", file=sys.stderr)
                    tool_results.append(await run_tool(session, block))
            messages.append({"role": "user", "content": tool_results})

    raise RuntimeError(f"Gave up after {MAX_TURNS} turns")


async def chat() -> None:
    """Talk to the agent in the terminal over several turns. Type quit to stop."""
    messages = []
    while True:
        text = input("> ").strip()
        if text.lower() == "quit":
            break
        messages.append({"role": "user", "content": text})
        reply = await run_agent(messages)
        print(reply)


def main() -> None:
    if not sys.argv[1:]:
        anyio.run(chat)
        return

    message = " ".join(sys.argv[1:])
    messages = [{"role": "user", "content": message}]
    print(anyio.run(run_agent, messages))


if __name__ == "__main__":
    main()
