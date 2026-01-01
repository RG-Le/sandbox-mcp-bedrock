"""Execution Sandbox MCP Server.

This is the main entry point for the MCP server that provides secure
code execution via AWS Bedrock AgentCore Code Interpreter.
"""

import asyncio
import sys
from contextlib import asynccontextmanager
from typing import AsyncIterator

import structlog
from mcp.server import Server
from mcp.server.stdio import stdio_server

from .config import Settings, StorageBackend as StorageBackendType, get_settings
from .access.controller import AccessController
from .interpreter.client import CodeInterpreterClient
from .interpreter.executor import CodeExecutor
from .session.manager import SessionManager
from .storage.local import LocalStorageBackend
from .storage.s3 import S3StorageBackend
from .storage.base import StorageBackend
from .tools.session_tools import register_session_tools
from .tools.execution_tools import register_execution_tools
from .tools.file_tools import register_file_tools


def configure_logging(settings: Settings) -> None:
    """Configure structured logging."""
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.UnicodeDecoder(),
            structlog.processors.JSONRenderer() if settings.log_level != "DEBUG"
            else structlog.dev.ConsoleRenderer(),
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    import logging
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stderr,
        level=getattr(logging, settings.log_level),
    )


def create_storage_backend(settings: Settings) -> StorageBackend:
    """Create the appropriate storage backend based on settings."""
    if settings.storage_backend == StorageBackendType.S3:
        return S3StorageBackend(settings)
    else:
        return LocalStorageBackend(settings)


@asynccontextmanager
async def create_app_context(
    settings: Settings,
) -> AsyncIterator[tuple[SessionManager, CodeExecutor, AccessController, StorageBackend, CodeInterpreterClient]]:
    """Create and initialize all application components.

    This context manager handles initialization and cleanup of all
    components in the correct order.
    """
    from .session.monitor import SessionMonitor
    
    logger = structlog.get_logger()
    log = logger.bind(component="app_context")

    # Create components
    log.info("Initializing application components")

    # Storage backend
    storage = create_storage_backend(settings)
    await storage.initialize()
    log.info("Storage backend initialized", backend=settings.storage_backend.value)

    # Code Interpreter client (uses default AWS interpreter)
    interpreter = CodeInterpreterClient(settings)
    await interpreter.initialize()
    log.info("Code Interpreter client initialized (using default interpreter)")

    # Executor
    executor = CodeExecutor(interpreter)

    # Access Controller
    access_controller = AccessController(storage)

    # Session Manager
    session_manager = SessionManager(interpreter, storage, settings)

    # Session Monitor (background task for auto-sync)
    monitor = SessionMonitor(session_manager, settings)
    
    log.info(
        "All components initialized successfully",
        auto_terminate=settings.auto_terminate_after_execution,
        session_monitor_enabled=settings.enable_session_monitor,
    )

    try:
        # Start the background monitor
        await monitor.start()
        
        yield session_manager, executor, access_controller, storage, interpreter
    finally:
        log.info("Shutting down application components")
        
        # Stop the monitor first
        await monitor.stop()
        
        # Force sync all remaining sessions before shutdown
        if monitor.is_running or session_manager.registry.sessions:
            log.info("Final sync of active sessions before shutdown")
            for session in list(session_manager.registry.sessions.values()):
                if session.is_active:
                    try:
                        await session_manager.terminate_session(
                            session.user_id, session.conv_id, sync_files=True
                        )
                        log.info("Session terminated", session_id=session.session_id)
                    except Exception as e:
                        log.warning(
                            "Failed to terminate session during shutdown",
                            session_id=session.session_id,
                            error=str(e),
                        )
        
        # Cleanup any remaining inactive sessions
        cleaned = await session_manager.cleanup_inactive_sessions()
        if cleaned:
            log.info("Cleaned up inactive sessions", count=len(cleaned))


def create_server(
    session_manager: SessionManager,
    executor: CodeExecutor,
    access_controller: AccessController,
    storage: StorageBackend,
    interpreter: CodeInterpreterClient,
) -> Server:
    """Create and configure the MCP server with all tools."""
    server = Server("execution-sandbox-mcp")

    # Register all tools
    register_session_tools(server, session_manager)
    register_execution_tools(server, session_manager, executor)
    register_file_tools(server, session_manager, interpreter, storage, access_controller)

    return server


async def run_server() -> None:
    """Run the MCP server."""
    settings = get_settings()
    configure_logging(settings)

    logger = structlog.get_logger()
    log = logger.bind(component="server")

    log.info(
        "Starting Execution Sandbox MCP Server",
        storage_backend=settings.storage_backend.value,
    )

    async with create_app_context(settings) as components:
        session_manager, executor, access_controller, storage, interpreter = components

        server = create_server(
            session_manager,
            executor,
            access_controller,
            storage,
            interpreter,
        )

        log.info("MCP Server ready, waiting for connections")

        async with stdio_server() as (read_stream, write_stream):
            await server.run(
                read_stream,
                write_stream,
                server.create_initialization_options(),
            )


def main() -> None:
    """Main entry point."""
    try:
        asyncio.run(run_server())
    except KeyboardInterrupt:
        pass
    except Exception as e:
        print(f"Fatal error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
