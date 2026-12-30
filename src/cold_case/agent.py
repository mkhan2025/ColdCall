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
MAX_TURNS = 10

# TODO(Minahil): write the system prompt. Things to cover:
#   - who Claude is talking to (a Chicago tenant, maybe stressed, not a lawyer)
#   - always call check_log before saying anything is or isn't a violation
#   - ask for missing facts (year, time zone, heating system) instead of guessing
#   - letters: only facts from the tenant, the tools, or city data
#   - not legal advice; point to the Metropolitan Tenants Organization, (773) 292-4988
# Tip: the server's `instructions` in server.py are a good starting point.
SYSTEM_PROMPT = "TODO(Minahil)"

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


async def run_agent(user_message: str) -> str:
    client = anthropic.AsyncAnthropic()  # reads ANTHROPIC_API_KEY from the environment
    messages = [{"role": "user", "content": user_message}]

    async with Client(mcp) as session:  # our real server, in memory
        tools = to_claude_tools((await session.list_tools()).tools)

        for _ in range(MAX_TURNS):
            response = await ask_claude(client, tools, messages)
            # TODO(Minahil): the loop body. In order:
            #   1. stop_reason "end_turn": Claude is done, return final_text(response).
            #   2. Anything else that isn't "tool_use" ("max_tokens", "refusal"):
            #      raise RuntimeError with the stop_reason. Don't run any tools.
            #   3. Append Claude's turn: {"role": "assistant", "content": response.content}
            #   4. For each block in response.content with block.type == "tool_use",
            #      await run_tool(session, block) and collect the results in a list.
            #   5. Append ONE user message whose content is that whole list.
            raise NotImplementedError(f"TODO(Minahil): handle {response.stop_reason!r}")

    raise RuntimeError(f"Gave up after {MAX_TURNS} turns")


def main() -> None:
    message = " ".join(sys.argv[1:]) or SAMPLE_MESSAGE
    print(anyio.run(run_agent, message))


if __name__ == "__main__":
    main()
