"""File operation MCP tools."""

import base64
from typing import Any

from mcp.server import Server
from mcp.types import Tool, TextContent
import structlog

from ..access.controller import AccessController
from ..access.modes import AccessContext, AccessMode
from ..interpreter.client import CodeInterpreterClient
from ..session.manager import SessionManager
from ..storage.base import StorageBackend
from ..storage.sync import FileSynchronizer

logger = structlog.get_logger()


def register_file_tools(
    server: Server,
    session_manager: SessionManager,
    interpreter: CodeInterpreterClient,
    storage: StorageBackend,
    access_controller: AccessController,
) -> None:
    """Register file operation tools with the MCP server.

    Args:
        server: MCP server instance
        session_manager: Session manager instance
        interpreter: Code interpreter client
        storage: Storage backend
        access_controller: Access controller instance
    """
    log = logger.bind(component="file_tools")
    synchronizer = FileSynchronizer(interpreter, storage)

    @server.list_tools()
    async def list_file_tools() -> list[Tool]:
        """List available file tools."""
        return [
            Tool(
                name="upload_file",
                description=(
                    "Upload a file to the current session. The file will be available "
                    "for code execution and will be saved to persistent storage when "
                    "the session ends."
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
                            "description": "Name for the file",
                        },
                        "content": {
                            "type": "string",
                            "description": "File content (text or base64 encoded)",
                        },
                        "encoding": {
                            "type": "string",
                            "enum": ["text", "base64"],
                            "default": "text",
                            "description": "Content encoding",
                        },
                    },
                    "required": ["user_id", "conv_id", "filename", "content"],
                },
            ),
            Tool(
                name="download_file",
                description=(
                    "Download a file from the current session. Returns the file content."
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
                            "description": "Name of the file to download",
                        },
                        "encoding": {
                            "type": "string",
                            "enum": ["text", "base64"],
                            "default": "text",
                            "description": "Output encoding",
                        },
                    },
                    "required": ["user_id", "conv_id", "filename"],
                },
            ),
            Tool(
                name="list_session_files",
                description=(
                    "List all files in the current interpreter session."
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
                    },
                    "required": ["user_id", "conv_id"],
                },
            ),
            Tool(
                name="list_workspace_files",
                description=(
                    "List files in the persistent workspace storage. In local mode, "
                    "shows only current conversation files. In global mode, can list "
                    "files from any of your conversations."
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
                        "target_conv_id": {
                            "type": "string",
                            "description": "Target conversation (global mode only, defaults to current)",
                        },
                        "path": {
                            "type": "string",
                            "default": "",
                            "description": "Subdirectory path to list",
                        },
                        "recursive": {
                            "type": "boolean",
                            "default": False,
                            "description": "Whether to list recursively",
                        },
                    },
                    "required": ["user_id", "conv_id"],
                },
            ),
            Tool(
                name="search_workspace",
                description=(
                    "Search for files across your workspace. In local mode, searches "
                    "only the current conversation. In global mode, searches across "
                    "all your conversations."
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
                        "query": {
                            "type": "string",
                            "description": "Search pattern (supports wildcards like *.py)",
                        },
                        "file_types": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "File extensions to filter (e.g., ['py', 'csv'])",
                        },
                        "max_results": {
                            "type": "integer",
                            "default": 20,
                            "description": "Maximum number of results",
                        },
                    },
                    "required": ["user_id", "conv_id", "query"],
                },
            ),
            Tool(
                name="load_file_to_session",
                description=(
                    "Load a file from workspace storage into the current interpreter "
                    "session. In global mode, can load files from any conversation."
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
                        "source_conv_id": {
                            "type": "string",
                            "description": "Source conversation (defaults to current)",
                        },
                        "filename": {
                            "type": "string",
                            "description": "Name of the file to load",
                        },
                    },
                    "required": ["user_id", "conv_id", "filename"],
                },
            ),
            Tool(
                name="sync_session",
                description=(
                    "Manually sync files between the session and persistent storage."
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
                        "direction": {
                            "type": "string",
                            "enum": ["to_session", "from_session", "both"],
                            "default": "from_session",
                            "description": "Sync direction",
                        },
                    },
                    "required": ["user_id", "conv_id"],
                },
            ),
        ]

    @server.call_tool()
    async def handle_file_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
        """Handle file tool calls."""
        log.info("File tool called", tool=name)

        try:
            if name == "upload_file":
                return await _upload_file(arguments, session_manager, interpreter, storage)
            elif name == "download_file":
                return await _download_file(arguments, session_manager, interpreter)
            elif name == "list_session_files":
                return await _list_session_files(arguments, session_manager, interpreter)
            elif name == "list_workspace_files":
                return await _list_workspace_files(
                    arguments, session_manager, storage, access_controller
                )
            elif name == "search_workspace":
                return await _search_workspace(
                    arguments, session_manager, storage, access_controller
                )
            elif name == "load_file_to_session":
                return await _load_file_to_session(
                    arguments, session_manager, interpreter, storage, access_controller
                )
            elif name == "sync_session":
                return await _sync_session(arguments, session_manager, synchronizer)
            else:
                return [TextContent(type="text", text=f"Unknown tool: {name}")]

        except Exception as e:
            log.error("Tool execution failed", tool=name, error=str(e))
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _upload_file(
    arguments: dict[str, Any],
    session_manager: SessionManager,
    interpreter: CodeInterpreterClient,
    storage: StorageBackend,
) -> list[TextContent]:
    """Upload a file to the session."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    filename = arguments["filename"]
    content_str = arguments["content"]
    encoding = arguments.get("encoding", "text")

    # Decode content
    if encoding == "base64":
        content = base64.b64decode(content_str)
    else:
        content = content_str.encode("utf-8")

    # Get or create session
    session = await session_manager.get_or_create_session(user_id, conv_id)

    # Upload to interpreter
    await interpreter.upload_file(session.session_id, filename, content)
    session.add_uploaded_file(filename)

    # Also save to storage
    file_info = await storage.write_file(user_id, conv_id, filename, content)

    return [
        TextContent(
            type="text",
            text=(
                f"✅ File uploaded successfully!\n\n"
                f"**Filename:** `{filename}`\n"
                f"**Size:** {file_info.size} bytes\n"
                f"**Available in:** Session and persistent storage"
            ),
        )
    ]


async def _download_file(
    arguments: dict[str, Any],
    session_manager: SessionManager,
    interpreter: CodeInterpreterClient,
) -> list[TextContent]:
    """Download a file from the session."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    filename = arguments["filename"]
    encoding = arguments.get("encoding", "text")

    # Get session
    session = await session_manager.get_session(user_id, conv_id)
    if not session:
        return [TextContent(type="text", text="No active session found.")]

    # Download from interpreter
    content = await interpreter.download_file(session.session_id, filename)

    # Encode output
    if encoding == "base64":
        content_str = base64.b64encode(content).decode("ascii")
        return [
            TextContent(
                type="text",
                text=(
                    f"**File:** `{filename}`\n"
                    f"**Size:** {len(content)} bytes\n"
                    f"**Encoding:** base64\n\n"
                    f"```\n{content_str}\n```"
                ),
            )
        ]
    else:
        try:
            content_str = content.decode("utf-8")
        except UnicodeDecodeError:
            content_str = base64.b64encode(content).decode("ascii")
            return [
                TextContent(
                    type="text",
                    text=(
                        f"**File:** `{filename}` (binary file, showing base64)\n"
                        f"**Size:** {len(content)} bytes\n\n"
                        f"```\n{content_str}\n```"
                    ),
                )
            ]

        return [
            TextContent(
                type="text",
                text=(
                    f"**File:** `{filename}`\n"
                    f"**Size:** {len(content)} bytes\n\n"
                    f"```\n{content_str}\n```"
                ),
            )
        ]


async def _list_session_files(
    arguments: dict[str, Any],
    session_manager: SessionManager,
    interpreter: CodeInterpreterClient,
) -> list[TextContent]:
    """List files in the interpreter session."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]

    # Get session
    session = await session_manager.get_session(user_id, conv_id)
    if not session:
        return [TextContent(type="text", text="No active session found.")]

    # List files
    files = await interpreter.list_files(session.session_id)

    if not files:
        return [TextContent(type="text", text="No files in the session.")]

    # Format file list
    file_list = "\n".join(
        f"- `{f['name']}` ({f.get('size', 'unknown')} bytes)"
        for f in files
        if not f["name"].startswith("__")
    )

    return [
        TextContent(
            type="text",
            text=f"**Files in Session**\n\n{file_list}",
        )
    ]


async def _list_workspace_files(
    arguments: dict[str, Any],
    session_manager: SessionManager,
    storage: StorageBackend,
    access_controller: AccessController,
) -> list[TextContent]:
    """List files in workspace storage."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    target_conv_id = arguments.get("target_conv_id", conv_id)
    path = arguments.get("path", "")
    recursive = arguments.get("recursive", False)

    # Get session for access mode
    session = await session_manager.get_session(user_id, conv_id)
    mode = session.access_mode if session else AccessMode.LOCAL

    # Create access context
    context = AccessContext(user_id=user_id, conv_id=conv_id, mode=mode)

    # Check access
    if target_conv_id != conv_id:
        access = await access_controller.check_file_access(
            context, target_conv_id, path, "read"
        )
        if not access.allowed:
            return [TextContent(type="text", text=f"Access denied: {access.reason}")]

    # List files
    files = await storage.list_files(user_id, target_conv_id, path, recursive)

    if not files:
        return [TextContent(type="text", text="No files found.")]

    # Format file list
    file_list = "\n".join(
        f"- {'📁' if f.is_directory else '📄'} `{f.path}` "
        f"({f.size} bytes)" if not f.is_directory else f"- 📁 `{f.path}/`"
        for f in files
    )

    location = f"conversation `{target_conv_id}`" if target_conv_id != conv_id else "current conversation"

    return [
        TextContent(
            type="text",
            text=f"**Files in {location}**\n\n{file_list}",
        )
    ]


async def _search_workspace(
    arguments: dict[str, Any],
    session_manager: SessionManager,
    storage: StorageBackend,
    access_controller: AccessController,
) -> list[TextContent]:
    """Search files in workspace."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    query = arguments["query"]
    file_types = arguments.get("file_types")
    max_results = arguments.get("max_results", 20)

    # Get session for access mode
    session = await session_manager.get_session(user_id, conv_id)
    mode = session.access_mode if session else AccessMode.LOCAL

    # Create access context
    context = AccessContext(user_id=user_id, conv_id=conv_id, mode=mode)

    # Get search scope
    allowed, conversations = await access_controller.check_search_scope(context)
    if not allowed:
        return [TextContent(type="text", text="Access denied for search.")]

    # Search in allowed conversations
    all_results = []
    for target_conv in conversations:
        results = await storage.search_files(
            user_id, query, target_conv, file_types, max_results - len(all_results)
        )
        all_results.extend(results)
        if len(all_results) >= max_results:
            break

    if not all_results:
        return [TextContent(type="text", text=f"No files matching `{query}` found.")]

    # Format results
    result_list = "\n".join(
        f"- 📄 `{f.path}` in `{f.metadata.get('conversation_id', 'unknown')}` ({f.size} bytes)"
        for f in all_results
    )

    scope = "all conversations" if mode == AccessMode.GLOBAL else "current conversation"

    return [
        TextContent(
            type="text",
            text=(
                f"**Search Results for `{query}`** (searching {scope})\n\n"
                f"{result_list}\n\n"
                f"Found {len(all_results)} file(s)"
            ),
        )
    ]


async def _load_file_to_session(
    arguments: dict[str, Any],
    session_manager: SessionManager,
    interpreter: CodeInterpreterClient,
    storage: StorageBackend,
    access_controller: AccessController,
) -> list[TextContent]:
    """Load a file from storage into the session."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    source_conv_id = arguments.get("source_conv_id", conv_id)
    filename = arguments["filename"]

    # Get session
    session = await session_manager.get_session(user_id, conv_id)
    if not session:
        return [TextContent(type="text", text="No active session found.")]

    # Create access context
    context = AccessContext(
        user_id=user_id,
        conv_id=conv_id,
        mode=session.access_mode,
        session_id=session.session_id,
    )

    # Check access
    access = await access_controller.can_load_file_to_session(
        context, source_conv_id, filename
    )
    if not access.allowed:
        return [TextContent(type="text", text=f"Access denied: {access.reason}")]

    # Read from storage
    content = await storage.read_file(user_id, source_conv_id, filename)

    # Upload to interpreter
    await interpreter.upload_file(session.session_id, filename, content)
    session.add_uploaded_file(filename)

    source_info = f" from conversation `{source_conv_id}`" if source_conv_id != conv_id else ""

    return [
        TextContent(
            type="text",
            text=(
                f"✅ File loaded into session{source_info}!\n\n"
                f"**Filename:** `{filename}`\n"
                f"**Size:** {len(content)} bytes"
            ),
        )
    ]


async def _sync_session(
    arguments: dict[str, Any],
    session_manager: SessionManager,
    synchronizer: FileSynchronizer,
) -> list[TextContent]:
    """Manually sync session files."""
    user_id = arguments["user_id"]
    conv_id = arguments["conv_id"]
    direction = arguments.get("direction", "from_session")

    # Get session
    session = await session_manager.get_session(user_id, conv_id)
    if not session:
        return [TextContent(type="text", text="No active session found.")]

    results = []

    if direction in ("to_session", "both"):
        result = await synchronizer.sync_to_interpreter(
            session.session_id, user_id, conv_id
        )
        results.append(
            f"**To Session:** {result.items_synced} synced, "
            f"{result.items_skipped} skipped, {result.items_failed} failed"
        )

    if direction in ("from_session", "both"):
        result = await synchronizer.sync_from_interpreter(
            session.session_id, user_id, conv_id
        )
        results.append(
            f"**From Session:** {result.items_synced} synced, "
            f"{result.items_skipped} skipped, {result.items_failed} failed"
        )

    return [
        TextContent(
            type="text",
            text=f"**Sync Complete**\n\n" + "\n".join(results),
        )
    ]
