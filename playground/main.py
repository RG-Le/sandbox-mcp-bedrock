import asyncio
import os
import sys
from pathlib import Path

# Add project root to python path so we can import src
project_root = Path(__file__).parent.parent
sys.path.append(str(project_root))

from dotenv import load_dotenv

from src.config import Settings
from src.storage.local import LocalStorageBackend
from src.interpreter.client import CodeInterpreterClient
from src.interpreter.executor import CodeExecutor
from src.session.manager import SessionManager
from src.session.monitor import SessionMonitor
from playground.cli import ExecutionSandboxCLI

async def main():
    # 1. Load Environment
    load_dotenv()
    
    settings = Settings()
    
    # 2. Initialize Components
    print("Initializing components...")
    
    # Storage
    storage = LocalStorageBackend(settings)
    await storage.initialize()
    
    # Interpreter Client (AWS)
    interpreter = CodeInterpreterClient(settings)
    await interpreter.initialize()

    # Code Executor
    executor = CodeExecutor(interpreter)
    
    # Session Manager
    session_manager = SessionManager(interpreter, storage, settings)
    
    # Session Monitor (Background)
    monitor = SessionMonitor(session_manager, settings)
    await monitor.start()
    print("Session Monitor started (background)")
    
    from src.access.controller import AccessController

    # Access Controller
    access_controller = AccessController(settings)

    # 3. Launch CLI
    # Pass all components needed for tools
    cli = ExecutionSandboxCLI(
        session_manager=session_manager,
        executor=executor,
        interpreter=interpreter,
        storage=storage,
        access_controller=access_controller,
        settings=settings
    )
    
    try:
        await cli.start()
    finally:
        print("Shutting down monitor...")
        await monitor.stop()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
