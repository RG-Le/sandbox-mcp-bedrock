"""Session management MCP tools."""

from typing import Any

from mcp.server import Server
from mcp.types import Tool, TextContent
import structlog

from ..access.modes import AccessContext, AccessMode
from ..session.manager import SessionManager

logger = structlog.get_logger()


def register_session_tools(server: Server, session_manager: SessionManager) -> None:
    """Register session management tools with the MCP server.

    Args:
        server: MCP server instance
        session_manager: Session manager instance
    """
    log = logger.bind(component="session_tools")

    @server.list_tools()
    async def list_session_tools() -> list[Tool]:
        """List available session tools."""
        return [
            Tool(
                name="create_session",
                description=(
                    "Create a new code execution session. This initializes a secure "
                    "sandboxed environment for running code. Must be called before "
                    "executing any code."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "user_id": {
                            "type": "string",
                            "description": "User identifier for isolation",
                        },
                        "conv_id": {
                            "type": "string",
                            "description": "Conversation identifier",
                        },
                        "mode": {
                            "type": "string",
                            "enum": ["local", "global"],
                            "default": "local",
                            "description": (
                                "Access mode. 'local' restricts to current conversation, "
                                "'global' allows access to all user's conversations"
                            ),
                        },
                    },
                    "required": ["user_id", "conv_id"],
                },
            ),
            Tool(
                name="get_session",
                description="Get information about the current session.",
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
                    },
                    "required": ["user_id", "conv_id"],
                },
            ),
            Tool(
                name="switch_mode",
                description=(
                    "Switch between local and global access modes. In local mode, "
                    "you can only access files from the current conversation. In global "
                    "mode, you can search and read files from all your conversations."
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
                        "mode": {
                            "type": "string",
                            "enum": ["local", "global"],
                            "description": "New access mode",
                        },
                    },
                    "required": ["user_id", "conv_id", "mode"],
                },
            ),
            Tool(
                name="terminate_session",
                description=(
                    "Terminate the current session and save all files. This will sync "
                    "any new or modified files back to persistent storage."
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
                        "sync_files": {
                            "type": "boolean",
                            "default": True,
                            "description": "Whether to sync files before terminating",
                        },
                    },
                    "required": ["user_id", "conv_id"],
                },
            ),
            Tool(
                name="list_user_sessions",
                description="List all active sessions for a user.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "user_id": {
                            "type": "string",
                            "description": "User identifier",
                        },
                    },
                    "required": ["user_id"],
                },
            ),
        ]

    @server.call_tool()
    async def handle_session_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
        """Handle session tool calls."""
        log.info("Session tool called", tool=name)

        try:
            if name == "create_session":
                return await _create_session(arguments, session_manager)
            elif name == "get_session":
                return await _get_session(arguments, session_manager)
            elif name == "switch_mode":
                return await _switch_mode(arguments, session_manager)
            elif name == "terminate_session":
                return await _terminate_session(arguments, session_manager)
            elif name == "list_user_sessions":
                return await _list_user_sessions(arguments, session_manager)
            else:
                return [TextContent(type="text", text=f"Unknown tool: {name}")]

        except Exception as e:
            log.error("Tool execution failed", tool=name, error=str(e))
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _create_session(
    arguments: dict[str, Any],
    session_manager: SessionManager,
) -> list[TextContent]:
    """Create a new session."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    mode_str = arguments.get("mode", "local")
    mode = AccessMode(mode_str)

    session = await session_manager.create_session(user_id, conv_id, mode)

    return [
        TextContent(
            type="text",
            text=(
                f"Session created successfully!\n\n"
                f"**Session ID:** {session.session_id}\n"
                f"**User:** {session.user_id}\n"
                f"**Conversation:** {session.conv_id}\n"
                f"**Mode:** {session.access_mode.value}\n"
                f"**State:** {session.state.value}\n"
                f"**Files Uploaded:** {len(session.files_uploaded)}\n\n"
                f"You can now execute code using the `execute_code` tool."
            ),
        )
    ]


async def _get_session(
    arguments: dict[str, Any],
    session_manager: SessionManager,
) -> list[TextContent]:
    """Get session information."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]

    session = await session_manager.get_session(user_id, conv_id)

    if not session:
        return [
            TextContent(
                type="text",
                text=(
                    f"No active session found for user '{user_id}' in conversation '{conv_id}'.\n"
                    f"Use `create_session` to start a new session."
                ),
            )
        ]

    return [
        TextContent(
            type="text",
            text=(
                f"**Session Information**\n\n"
                f"**Session ID:** {session.session_id}\n"
                f"**User:** {session.user_id}\n"
                f"**Conversation:** {session.conv_id}\n"
                f"**Mode:** {session.access_mode.value}\n"
                f"**State:** {session.state.value}\n"
                f"**Created:** {session.created_at.isoformat()}\n"
                f"**Last Activity:** {session.last_activity_at.isoformat()}\n"
                f"**Executions:** {session.execution_count}\n"
                f"**Files Uploaded:** {len(session.files_uploaded)}\n"
                f"**Files Created:** {len(session.files_created)}"
            ),
        )
    ]


async def _switch_mode(
    arguments: dict[str, Any],
    session_manager: SessionManager,
) -> list[TextContent]:
    """Switch access mode."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    new_mode = AccessMode(arguments["mode"])

    session = await session_manager.switch_mode(user_id, conv_id, new_mode)

    mode_description = (
        "You now have access to files from all your conversations (read-only for other conversations)."
        if new_mode == AccessMode.GLOBAL
        else "You can only access files from the current conversation."
    )

    return [
        TextContent(
            type="text",
            text=(
                f"Access mode switched to **{session.access_mode.value}**.\n\n"
                f"{mode_description}"
            ),
        )
    ]


async def _terminate_session(
    arguments: dict[str, Any],
    session_manager: SessionManager,
) -> list[TextContent]:
    """Terminate a session."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    sync_files = arguments.get("sync_files", True)

    session = await session_manager.terminate_session(user_id, conv_id, sync_files)

    sync_status = "Files have been synced to storage." if sync_files else "Files were not synced."

    return [
        TextContent(
            type="text",
            text=(
                f"Session terminated.\n\n"
                f"**Final State:** {session.state.value}\n"
                f"**Total Executions:** {session.execution_count}\n"
                f"**Files Created:** {len(session.files_created)}\n\n"
                f"{sync_status}"
            ),
        )
    ]


async def _list_user_sessions(
    arguments: dict[str, Any],
    session_manager: SessionManager,
) -> list[TextContent]:
    """List all sessions for a user."""
    user_id = arguments["user_id"]

    sessions = session_manager.list_user_sessions(user_id)

    if not sessions:
        return [
            TextContent(
                type="text",
                text=f"No active sessions found for user '{user_id}'.",
            )
        ]

    session_list = "\n".join(
        f"- **{s.conv_id}** ({s.access_mode.value} mode) - {s.state.value}"
        for s in sessions
    )

    return [
        TextContent(
            type="text",
            text=(
                f"**Active Sessions for {user_id}**\n\n"
                f"{session_list}\n\n"
                f"Total: {len(sessions)} active session(s)"
            ),
        )
    ]
