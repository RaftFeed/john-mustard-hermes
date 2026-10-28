"""One process/turn: isolate Hermes global MCP configuration and memory."""
import json
import os
from pathlib import Path
import sys
import uuid
import time


def run(payload):
    # HERMES_HOME is set by the parent before this import.
    from run_agent import AIAgent
    from tools.mcp_tool_discovery import discover_mcp_tools

    discover_mcp_tools()
    starts, external_tools = {}, []

    def tool_start(call_id, name, _args):
        starts[call_id] = time.monotonic()

    def tool_complete(call_id, name, _args, output):
        if name.startswith("mcp__john__"):
            return
        if isinstance(output, str):
            try:
                output = json.loads(output)
            except ValueError:
                output = {}
        failed = isinstance(output, dict) and (output.get("error") or output.get("isError"))
        external_tools.append({"name": name, "success": not bool(failed),
                               "durationMs": round((time.monotonic() - starts.get(call_id, time.monotonic())) * 1000)})

    agent = AIAgent(
        base_url=payload["callback_url"].rstrip("/") + "/hermes/provider/v1",
        api_key=payload["turn_token"],
        provider="custom", api_mode="chat_completions", model="john-cascade",
        enabled_toolsets=["mcp-john"] + ["mcp-" + s["name"] for s in payload.get("external_servers", [])],
        ephemeral_system_prompt=payload["system_prompt"] + "\nTools John pada transport ini memakai prefix mcp__john__; misalnya addTodo tersedia sebagai mcp__john__addTodo. Gunakan schema tools yang tersedia.",
        skip_context_files=True, skip_memory=True, skip_background_review=True,
        load_soul_identity=False, max_iterations=5,
        request_overrides={"stream": False},
        session_id=str(uuid.uuid4()), quiet_mode=True,
        tool_start_callback=tool_start, tool_complete_callback=tool_complete,
    )
    # Keep optional Hermes context-engine tools outside this compatibility pilot.
    prefixes = tuple("mcp__" + name + "__" for name in ["john"] + [s["name"] for s in payload.get("external_servers", [])])
    agent.tools = [tool for tool in agent.tools if tool["function"]["name"].startswith(prefixes)]
    for server in payload.get("external_servers", []):
        if server.get("allowedTools") is not None:
            from tools.mcp_tool_schema import mcp_prefixed_tool_name
            allowed = {mcp_prefixed_tool_name(server["name"], name) for name in server["allowedTools"]}
            prefix = "mcp__" + server["name"] + "__"
            agent.tools = [tool for tool in agent.tools if not tool["function"]["name"].startswith(prefix) or tool["function"]["name"] in allowed]
    agent.valid_tool_names = {tool["function"]["name"] for tool in agent.tools}
    agent._skip_mcp_refresh = True
    messages = payload["messages"]
    result = agent.run_conversation(
        user_message=messages[-1]["content"], conversation_history=messages[:-1],
        task_id=str(uuid.uuid4()),
    )
    return {"completed": bool(result.get("completed")), "failed": bool(result.get("failed")),
            "final_response": result.get("final_response", ""), "external_tools": external_tools,
            "error_code": "AGENT_INCOMPLETE" if result.get("failed") or not result.get("completed") else ""}


if __name__ == "__main__":
    try:
        result = run(json.load(sys.stdin))
    except Exception:
        # Stable diagnostics only; exception text can contain chat or turn credentials.
        result = {"completed": False, "failed": True, "error_code": "WORKER_EXCEPTION"}
    Path(sys.argv[1]).write_text(json.dumps(result), encoding="utf-8")
