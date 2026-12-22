"""Exercise the OpenAI Agents SDK tool locally, with no Runner or model traffic."""

import asyncio
import json
from agents import function_tool
from agents.tool_context import ToolContext
from bridge import check_order


@function_tool
def audit_order(task_id: str, proposal_json: str = "") -> str:
    """Replay one public benchmark order or score a synthetic host proposal."""
    proposal = json.loads(proposal_json) if proposal_json else None
    return json.dumps(check_order(task_id, proposal))


async def smoke():
    args = json.dumps({"task_id": "T10-W16-1", "proposal_json": ""})
    raw = await audit_order.on_invoke_tool(
        ToolContext(context=None, tool_name=audit_order.name, tool_call_id="local", tool_arguments=args), args
    )
    result = json.loads(raw)
    assert result["task"] == "T10-W16-1" and result["expected"] == "REVIEW"
    print(result["task"], result["action"])


if __name__ == "__main__":
    asyncio.run(smoke())
