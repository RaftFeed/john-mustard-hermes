"""One process/turn: isolate Hermes global MCP configuration and memory."""
import json
import os
from pathlib import Path
import sys
import uuid
import time
from native_tools import native_enabled, advanced_enabled, NATIVE_TOOLS, NATIVE_TOOLSETS, ADVANCED_TOOLS, OWNER_GUIDANCE, ADVANCED_GUIDANCE


def tool_failed(output):
    if isinstance(output, str):
        try:
            if output.startswith("<untrusted_tool_result"):
                output, _ = json.JSONDecoder().raw_decode(output[output.index("{"):])
            else: output = json.loads(output)
        except (ValueError, TypeError): return False
    if not isinstance(output, dict): return False
    children = output.get("results")
    children = children if isinstance(children, list) else []
    return bool(output.get("error") or output.get("isError") or output.get("success") is False
                or output.get("exit_code") not in (None, 0) or output.get("status") in ("error", "failed")
                or output.get("exit_reason") in ("error", "max_iterations")
                or any(tool_failed(item) for item in children if isinstance(item, dict)))


def run(payload):
    # HERMES_HOME is set by the parent before this import.
    from run_agent import AIAgent
    from tools.mcp_tool_discovery import discover_mcp_tools

    native = native_enabled(payload)
    advanced = advanced_enabled(payload)
    if advanced:
        # This bridge has one bounded HTTP turn, no gateway event loop to deliver
        # fire-and-forget child results. Join native children before worker exit.
        # Adapter targets the pinned Hermes revision's model dispatch policy.
        from tools import delegate_tool
        delegate_tool._model_background_value = lambda _args, _parent=None: False
    discover_mcp_tools()
    starts, external_tools = {}, []

    def tool_start(call_id, name, _args):
        starts[call_id] = time.monotonic()

    def tool_complete(call_id, name, _args, output):
        if name.startswith("mcp__john__"):
            return
        failed = tool_failed(output)
        external_tools.append({"name": name, "success": not bool(failed),
                               "durationMs": round((time.monotonic() - starts.get(call_id, time.monotonic())) * 1000)})

    session_db, history = None, payload["messages"][:-1]
    session_id = str(uuid.uuid4())
    if advanced:
        from hermes_state import SessionDB
        session_db = SessionDB(Path(os.environ["HERMES_OWNER_STATE_DIR"]) / "state.db")
        session_id = payload["session_key"]
        try:
            resolved = session_db.resolve_resume_session_id(session_id)
            if resolved:
                session_id = resolved
                session_db.assert_resume_safe(session_id)
                history, _display = session_db.get_resume_conversations(session_id)
        except (KeyError, ValueError):
            pass
    agent = AIAgent(
        base_url=payload["callback_url"].rstrip("/") + "/hermes/provider/v1",
        api_key=payload["turn_token"],
        provider="custom", api_mode="chat_completions", model="john-cascade",
        enabled_toolsets=["mcp-john"] + ["mcp-" + s["name"] for s in payload.get("external_servers", [])] + (NATIVE_TOOLSETS if native else []) + (["browser-use", "delegation", "session_search", "memory"] if advanced else []),
        ephemeral_system_prompt=payload["system_prompt"] + "\nTools John pada transport ini memakai prefix mcp__john__; misalnya addTodo tersedia sebagai mcp__john__addTodo. Gunakan schema tools yang tersedia." + (OWNER_GUIDANCE if native else "") + (ADVANCED_GUIDANCE if advanced else ""),
        skip_context_files=not advanced, skip_memory=not advanced, skip_background_review=True,
        load_soul_identity=False, max_iterations=20 if native else 5,
        request_overrides={"stream": False},
        session_id=session_id, session_db=session_db, checkpoints_enabled=advanced, cwd="/workspace" if advanced else None, quiet_mode=True,
        tool_start_callback=tool_start, tool_complete_callback=tool_complete,
    )
    # Native tools require both operator enablement and a trusted owner turn.
    prefixes = tuple("mcp__" + name + "__" for name in ["john"] + [s["name"] for s in payload.get("external_servers", [])])
    agent.tools = [tool for tool in agent.tools if tool["function"]["name"].startswith(prefixes) or (native and tool["function"]["name"] in NATIVE_TOOLS) or (advanced and tool["function"]["name"] in ADVANCED_TOOLS)]
    for server in payload.get("external_servers", []):
        if server.get("allowedTools") is not None:
            from tools.mcp_tool_schema import mcp_prefixed_tool_name
            allowed = {mcp_prefixed_tool_name(server["name"], name) for name in server["allowedTools"]}
            prefix = "mcp__" + server["name"] + "__"
            agent.tools = [tool for tool in agent.tools if not tool["function"]["name"].startswith(prefix) or tool["function"]["name"] in allowed]
    agent.valid_tool_names = {tool["function"]["name"] for tool in agent.tools}
    agent._skip_mcp_refresh = True
    if advanced: agent._end_session_on_close = False
    messages = payload["messages"]
    result = agent.run_conversation(
        user_message=messages[-1]["content"], conversation_history=history,
        task_id=str(uuid.uuid4()),
    )
    if hasattr(agent, "close"): agent.close()
    if session_db is not None: session_db.close()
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
