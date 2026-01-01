"""Code execution MCP tools."""

from typing import Any

from mcp.server import Server
from mcp.types import Tool, TextContent
import structlog

from ..interpreter.executor import CodeExecutor, ExecutionStatus
from ..session.manager import SessionManager

logger = structlog.get_logger()


def register_execution_tools(
    server: Server,
    session_manager: SessionManager,
    executor: CodeExecutor,
) -> None:
    """Register code execution tools with the MCP server.

    Args:
        server: MCP server instance
        session_manager: Session manager instance
        executor: Code executor instance
    """
    log = logger.bind(component="execution_tools")

    @server.list_tools()
    async def list_execution_tools() -> list[Tool]:
        """List available execution tools."""
        return [
            Tool(
                name="execute_code",
                description=(
                    "Execute code in the sandboxed environment. Supports Python, "
                    "JavaScript, and TypeScript. The code runs in an isolated "
                    "container with access to common data science libraries."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "user_id": {
                            "type": "string",
                            "description": "User identifier",
                        },
                        "conv_id": {
                            "type": "string",
                            "description": "Conversation identifier",
                        },
                        "code": {
                            "type": "string",
                            "description": "Code to execute",
                        },
                        "language": {
                            "type": "string",
                            "enum": ["python", "javascript", "typescript"],
                            "default": "python",
                            "description": "Programming language",
                        },
                        "auto_terminate": {
                            "type": "boolean",
                            "description": (
                                "Override auto-termination behavior for this execution. "
                                "If True, session will be terminated and files synced after execution. "
                                "If False, session stays active. If not provided, uses server default."
                            ),
                        },
                    },
                    "required": ["user_id", "conv_id", "code"],
                },
            ),
            Tool(
                name="execute_with_context",
                description=(
                    "Execute code with pre-defined context variables. Useful for "
                    "passing data to the code without including it in the code itself."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "user_id": {
                            "type": "string",
                            "description": "User identifier",
                        },
                        "conv_id": {
                            "type": "string",
                            "description": "Conversation identifier",
                        },
                        "code": {
                            "type": "string",
                            "description": "Code to execute",
                        },
                        "context": {
                            "type": "object",
                            "description": "Variables to inject into the execution context",
                            "additionalProperties": True,
                        },
                        "language": {
                            "type": "string",
                            "enum": ["python"],
                            "default": "python",
                            "description": "Programming language (only Python supports context)",
                        },
                    },
                    "required": ["user_id", "conv_id", "code", "context"],
                },
            ),
            Tool(
                name="run_script",
                description=(
                    "Run a script file that has been uploaded to the session. "
                    "The file must already exist in the interpreter environment."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "user_id": {
                            "type": "string",
                            "description": "User identifier",
                        },
                        "conv_id": {
                            "type": "string",
                            "description": "Conversation identifier",
                        },
                        "filename": {
                            "type": "string",
                            "description": "Name of the script file to run",
                        },
                        "language": {
                            "type": "string",
                            "enum": ["python", "javascript", "typescript"],
                            "description": "Programming language (auto-detected from extension if not specified)",
                        },
                    },
                    "required": ["user_id", "conv_id", "filename"],
                },
            ),
        ]

    @server.call_tool()
    async def handle_execution_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
        """Handle execution tool calls."""
        log.info("Execution tool called", tool=name)

        try:
            if name == "execute_code":
                return await _execute_code(arguments, session_manager, executor)
            elif name == "execute_with_context":
                return await _execute_with_context(arguments, session_manager, executor)
            elif name == "run_script":
                return await _run_script(arguments, session_manager, executor)
            else:
                return [TextContent(type="text", text=f"Unknown tool: {name}")]

        except Exception as e:
            log.error("Tool execution failed", tool=name, error=str(e))
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _execute_code(
    arguments: dict[str, Any],
    session_manager: SessionManager,
    executor: CodeExecutor,
) -> list[TextContent]:
    """Execute code in the interpreter."""
    from ..config import get_settings
    
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    code = arguments["code"]
    language = arguments.get("language", "python")
    # Allow per-call override of auto-terminate behavior
    auto_terminate = arguments.get("auto_terminate")
    
    settings = get_settings()

    # Get or create session
    session = await session_manager.get_or_create_session(user_id, conv_id)

    # Execute code
    result = await executor.execute(session.session_id, code, language)

    # Update session tracking
    session.increment_execution()
    for filename in result.files_created:
        session.add_created_file(filename)

    # Handle auto-termination
    # Priority: per-call override > settings default
    should_terminate = (
        auto_terminate if auto_terminate is not None 
        else settings.auto_terminate_after_execution
    )
    
    termination_note = ""
    if should_terminate:
        try:
            await session_manager.terminate_session(user_id, conv_id, sync_files=True)
            termination_note = "\n\n📦 *Session auto-terminated. Files synced to storage.*"
        except Exception as e:
            termination_note = f"\n\n⚠️ *Auto-termination failed: {e}*"

    # Format response
    response = _format_execution_result(result, language)
    if termination_note:
        response[0] = TextContent(
            type="text",
            text=response[0].text + termination_note
        )
    
    return response


async def _execute_with_context(
    arguments: dict[str, Any],
    session_manager: SessionManager,
    executor: CodeExecutor,
) -> list[TextContent]:
    """Execute code with context variables."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    code = arguments["code"]
    context = arguments["context"]
    language = arguments.get("language", "python")

    # Get or create session
    session = await session_manager.get_or_create_session(user_id, conv_id)

    # Execute with context
    result = await executor.execute_with_context(
        session.session_id, code, context, language
    )

    # Update session tracking
    session.increment_execution()
    for filename in result.files_created:
        session.add_created_file(filename)

    # Format response
    return _format_execution_result(result, language, context_vars=list(context.keys()))


async def _run_script(
    arguments: dict[str, Any],
    session_manager: SessionManager,
    executor: CodeExecutor,
) -> list[TextContent]:
    """Run a script file."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    filename = arguments["filename"]
    language = arguments.get("language")

    # Get session (must exist)
    session = await session_manager.get_session(user_id, conv_id)
    if not session:
        return [
            TextContent(
                type="text",
                text=(
                    "No active session found. Please create a session first using "
                    "`create_session` and ensure the script file is uploaded."
                ),
            )
        ]

    # Run script
    result = await executor.run_script_file(session.session_id, filename, language)

    # Update session tracking
    session.increment_execution()
    for fname in result.files_created:
        session.add_created_file(fname)

    # Format response
    return _format_execution_result(result, language or "auto", script_name=filename)


def _format_execution_result(
    result: Any,
    language: str,
    context_vars: list[str] | None = None,
    script_name: str | None = None,
) -> list[TextContent]:
    """Format execution result for display."""
    # Status indicator
    if result.status == ExecutionStatus.SUCCESS:
        status_icon = "✅"
        status_text = "Success"
    elif result.status == ExecutionStatus.ERROR:
        status_icon = "❌"
        status_text = "Error"
    else:
        status_icon = "⏱️"
        status_text = "Timeout"

    # Build response
    parts = [f"{status_icon} **Execution {status_text}**"]

    if script_name:
        parts.append(f"\n**Script:** `{script_name}`")

    parts.append(f"\n**Language:** {language}")
    parts.append(f"\n**Execution Time:** {result.execution_time_ms:.2f}ms")

    if context_vars:
        parts.append(f"\n**Context Variables:** {', '.join(context_vars)}")

    # Output
    if result.output:
        parts.append(f"\n\n### Output\n```\n{result.output}\n```")

    # Error
    if result.error:
        parts.append(f"\n\n### Error\n```\n{result.error}\n```")

    # Return value
    if result.return_value is not None:
        parts.append(f"\n\n### Return Value\n```\n{result.return_value}\n```")

    # Files created/modified
    if result.files_created:
        files_list = ", ".join(f"`{f}`" for f in result.files_created)
        parts.append(f"\n\n**Files Created:** {files_list}")

    if result.files_modified:
        files_list = ", ".join(f"`{f}`" for f in result.files_modified)
        parts.append(f"\n\n**Files Modified:** {files_list}")

    return [TextContent(type="text", text="".join(parts))]
