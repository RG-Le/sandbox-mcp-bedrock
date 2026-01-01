import asyncio
import sys
import logging
import base64
from typing import Optional, Any
from pathlib import Path

from mcp.types import TextContent

from src.config import Settings
from src.session.manager import SessionManager
from src.interpreter.executor import CodeExecutor
from src.interpreter.client import CodeInterpreterClient
from src.storage.base import StorageBackend
from src.access.controller import AccessController

# Import tool implementations directly
# We access the internal handler functions to simulate server calls exactly
from src.tools import session_tools, execution_tools, file_tools

# Configure logging to stdout for the playground, but keep it clean
logging.basicConfig(level=logging.INFO, format='%(message)s')

class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'

class ExecutionSandboxCLI:
    def __init__(
        self, 
        session_manager: SessionManager, 
        executor: CodeExecutor, 
        interpreter: CodeInterpreterClient,
        storage: StorageBackend,
        access_controller: AccessController,
        settings: Settings
    ):
        self.manager = session_manager
        self.executor = executor
        self.interpreter = interpreter
        self.storage = storage
        self.access_controller = access_controller
        self.settings = settings
        
        self.current_user: Optional[str] = None
        self.current_conv: Optional[str] = None
        
        # Pre-defined users
        self.users = ["developer", "tester", "admin"]
        
    async def start(self):
        print(f"{Colors.HEADER}{Colors.BOLD}Execution Sandbox Playground (MCP Tool Mode){Colors.ENDC}")
        print("Interactive testing environment strictly using MCP Server Tool logic")
        print("-" * 50)
        
        try:
            while True:
                if not self.current_user:
                    self._select_user()
                    continue
                    
                if not self.current_conv:
                    await self._select_conversation()
                    continue
                
                # Main REPL loop
                try:
                    cmd = await self._get_input(f"{Colors.GREEN}{self.current_user}@{self.current_conv}{Colors.ENDC} $ ")
                    if not cmd:
                        continue
                        
                    await self._handle_command(cmd)
                    
                except KeyboardInterrupt:
                    print("\nUse 'quit' or 'exit' to leave.")
                    
        except EOFError:
            print("\nExiting...")
        finally:
            await self._cleanup()

    def _select_user(self):
        print(f"\n{Colors.BLUE}Select User:{Colors.ENDC}")
        for i, user in enumerate(self.users, 1):
            print(f"{i}. {user}")
        
        while True:
            choice = input("Choice (1-3): ").strip()
            try:
                idx = int(choice) - 1
                if 0 <= idx < len(self.users):
                    self.current_user = self.users[idx]
                    print(f"Selected user: {Colors.BOLD}{self.current_user}{Colors.ENDC}")
                    return
            except ValueError:
                pass
            print("Invalid choice.")

    async def _select_conversation(self):
        print(f"\n{Colors.BLUE}Select Conversation:{Colors.ENDC}")
        
        # We can use the list_workspace_files tool logic implicitly here, 
        # or just use storage directly for user selection phase (not strictly a tool op)
        conversations = []
        try:
            conversations = await self.storage.list_conversations(self.current_user)
        except Exception as e:
            print(f"Error listing conversations: {e}")

        if conversations:
            print("Existing:")
            for i, conv in enumerate(conversations, 1):
                print(f"{i}. {conv}")
            print(f"{len(conversations) + 1}. [Create New]")
        else:
            print("No existing conversations.")
            print("1. [Create New]")

        while True:
            choice = input(f"Choice (1-{len(conversations) + 1}): ").strip()
            try:
                idx = int(choice) - 1
                if idx == len(conversations):
                    # Create new
                    new_conv = input("Enter new conversation ID: ").strip()
                    if new_conv:
                        self.current_conv = new_conv
                        return
                elif 0 <= idx < len(conversations):
                    self.current_conv = conversations[idx]
                    return
            except ValueError:
                pass
            print("Invalid choice.")

    async def _get_input(self, prompt: str) -> str:
        return await asyncio.to_thread(input, prompt)

    async def _handle_command(self, cmd_line: str):
        parts = cmd_line.strip().split()
        if not parts: return
        
        cmd = parts[0].lower()
        args = parts[1:]

        try:
            if cmd in ["quit", "exit"]:
                print("Exiting playground.")
                sys.exit(0)
                
            elif cmd == "switch":
                self.current_user = None
                self.current_conv = None
                return

            elif cmd == "clear":
                print("\033c", end="")
                
            elif cmd == "help":
                self._print_help()

            elif cmd == "session":
                await self._handle_session_command(args)

            elif cmd == "exec":
                await self._handle_exec_command(args)
                
            elif cmd == "files":
                await self._handle_file_command(args)
                
            elif cmd == "status":
                await self._show_status()

            else:
                print(f"Unknown command: {cmd}")
                
        except Exception as e:
            print(f"{Colors.FAIL}Error executing command: {e}{Colors.ENDC}")

    def _print_help(self):
        print(f"\n{Colors.BOLD}Commands:{Colors.ENDC}")
        print("  session <start|stop>                              Manage session")
        print("  exec                                              Execute code")
        print("  files <ls|upload|download>                        Manage files")
        print("  status                                            Show status")
        print("  switch                                            Switch user/context")
        print("  quit                                              Exit")

    def _print_tool_response(self, response: list[TextContent]):
        """Helper to print MCP tool responses."""
        for content in response:
            print(content.text)

    # --- SESSION TOOLS ---

    async def _handle_session_command(self, args: list[str]):
        if not args:
            print("Usage: session <start|stop>")
            return
            
        subcmd = args[0].lower()
        
        if subcmd == "start":
            # Just use defaults to keep it simple, or ask optionally.
            # Using the tool implementation: _create_session
            arguments = {
                "user_id": self.current_user,
                "conv_id": self.current_conv,
                "mode": "local"
            }
            print(f"Calling tool: create_session({arguments})")
            response = await session_tools._create_session(arguments, self.manager)
            self._print_tool_response(response)

        elif subcmd == "stop":
            arguments = {
                "user_id": self.current_user,
                "conv_id": self.current_conv,
                "sync_files": True
            }
            print(f"Calling tool: terminate_session({arguments})")
            response = await session_tools._terminate_session(arguments, self.manager)
            self._print_tool_response(response)

    # --- EXECUTION TOOLS ---

    async def _handle_exec_command(self, args: list[str]):
        print(f"{Colors.BLUE}Enter code (end with empty line):{Colors.ENDC}")
        code_lines = []
        while True:
            line = await self._get_input("... ")
            if not line:
                break
            code_lines.append(line)
        
        code = "\n".join(code_lines)
        if not code: return

        # Call execute_code tool
        arguments = {
            "user_id": self.current_user,
            "conv_id": self.current_conv,
            "code": code,
            "language": "python"
        }
        
        print("Calling tool: execute_code(...)")
        response = await execution_tools._execute_code(arguments, self.manager, self.executor)
        self._print_tool_response(response)

    # --- FILE TOOLS ---

    async def _handle_file_command(self, args: list[str]):
        if not args:
            print("Usage: files <ls|upload|download>")
            return
            
        cmd = args[0].lower()
        session = await self.manager.get_session(self.current_user, self.current_conv)
        is_active = session and session.is_active

        if cmd == "ls":
            if not is_active:
                # Use list_workspace_files tool
                arguments = {
                    "user_id": self.current_user,
                    "conv_id": self.current_conv
                }
                print(f"Calling tool: list_workspace_files({arguments})")
                response = await file_tools._list_workspace_files(
                    arguments, self.manager, self.storage, self.access_controller
                )
                self._print_tool_response(response)
            else:
                # Use list_session_files tool
                arguments = {
                    "user_id": self.current_user,
                    "conv_id": self.current_conv
                }
                print(f"Calling tool: list_session_files({arguments})")
                response = await file_tools._list_session_files(
                    arguments, self.manager, self.interpreter
                )
                self._print_tool_response(response)

        elif cmd == "upload":
            if len(args) < 2:
                print("Usage: files upload <local_path>")
                return
            path = args[1]
            try:
                # Read local file
                with open(path, "rb") as f:
                    content_bytes = f.read()
                
                filename = Path(path).name
                # Encode to base64 for the tool
                content_b64 = base64.b64encode(content_bytes).decode('ascii')
                
                arguments = {
                    "user_id": self.current_user,
                    "conv_id": self.current_conv,
                    "filename": filename,
                    "content": content_b64,
                    "encoding": "base64"
                }
                
                # Use upload_file tool
                print(f"Calling tool: upload_file({filename})")
                response = await file_tools._upload_file(
                    arguments, self.manager, self.interpreter, self.storage
                )
                self._print_tool_response(response)
                
            except Exception as e:
                print(f"{Colors.FAIL}Upload failed: {e}{Colors.ENDC}")

        elif cmd == "download":
            if len(args) < 2:
                print("Usage: files download <filename>")
                return
            filename = args[1]
            try:
                # Use download_file tool
                # NOTE: Tool only downloads from SESSION.
                # If we want to read from storage, we technically check if session active.
                # If not active, we can't use _download_file tool (it errors).
                # But we can read from storage directly if we want playground to verify persistence.
                
                if is_active:
                    arguments = {
                        "user_id": self.current_user,
                        "conv_id": self.current_conv,
                        "filename": filename,
                        "encoding": "base64"
                    }
                    print(f"Calling tool: download_file({filename})")
                    response = await file_tools._download_file(
                        arguments, self.manager, self.interpreter
                    )
                    
                    # Extract content from response text (it's formatted markdown)
                    # This is tricky because the tool returns text meant for LLM.
                    # We have to parse it back out for the CLI to be useful.
                    # Or we just assume the tool works and print the result.
                    
                    # For CLI usability, we should try to save it.
                    # The response format in _download_file is:
                    # ```\n{content}\n```
                    
                    text_resp = response[0].text
                    if "```" in text_resp:
                        # Simple extraction
                        content_str = text_resp.split("```")[1].strip()
                        content_bytes = base64.b64decode(content_str)
                        
                        with open(filename, "wb") as f:
                            f.write(content_bytes)
                        print(f"{Colors.GREEN}Saved {filename} to local disk.{Colors.ENDC}")
                    else:
                        print("Could not extract file content from tool response.")
                        print(text_resp)
                
                else:
                    # Fallback to direct storage read for verification
                    print(f"Session not active. reading from storage directly...")
                    content = await self.storage.read_file(self.current_user, self.current_conv, filename)
                    with open(filename, "wb") as f:
                        f.write(content)
                    print(f"{Colors.GREEN}Saved {filename} to local disk (from storage).{Colors.ENDC}")

            except Exception as e:
                print(f"{Colors.FAIL}Download failed: {e}{Colors.ENDC}")

    async def _show_status(self):
        # Use get_session tool
        arguments = {
            "user_id": self.current_user,
            "conv_id": self.current_conv
        }
        print(f"Calling tool: get_session({arguments})")
        response = await session_tools._get_session(arguments, self.manager)
        self._print_tool_response(response)

    async def _cleanup(self):
        print("Cleaning up...")
