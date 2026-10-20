"""One process/turn: isolate Hermes global MCP configuration and memory."""
import json
import os
from pathlib import Path
import sys
import uuid


def run(payload):
    # HERMES_HOME is set by the parent before this import.
    from run_agent import AIAgent
    from tools.mcp_tool_discovery import discover_mcp_tools

    discover_mcp_tools()

    agent = AIAgent(
        base_url=payload["callback_url"].rstrip("/") + "/hermes/provider/v1",
        api_key=payload["turn_token"],
        provider="custom", api_mode="chat_completions", model="john-cascade",
        enabled_toolsets=["mcp-john"],
        ephemeral_system_prompt=payload["system_prompt"] + "\nTools John pada transport ini memakai prefix mcp__john__; misalnya addTodo tersedia sebagai mcp__john__addTodo. Gunakan schema tools yang tersedia.",
        skip_context_files=True, skip_memory=True, skip_background_review=True,
        load_soul_identity=False, max_iterations=5,
        request_overrides={"stream": False},
        session_id=str(uuid.uuid4()), quiet_mode=True,
    )
    # Keep optional Hermes context-engine tools outside this compatibility pilot.
    agent.tools = [tool for tool in agent.tools if tool["function"]["name"].startswith("mcp__john__")]
    agent.valid_tool_names = {tool["function"]["name"] for tool in agent.tools}
    agent._skip_mcp_refresh = True
    messages = payload["messages"]
    result = agent.run_conversation(
        user_message=messages[-1]["content"], conversation_history=messages[:-1],
        task_id=str(uuid.uuid4()),
    )
    return {"completed": bool(result.get("completed")), "failed": bool(result.get("failed")),
            "final_response": result.get("final_response", "")}


if __name__ == "__main__":
    result = run(json.load(sys.stdin))
    Path(sys.argv[1]).write_text(json.dumps(result), encoding="utf-8")
