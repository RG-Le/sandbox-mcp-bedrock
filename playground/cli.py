import asyncio
import sys
import logging
from typing import Optional
from datetime import datetime

from src.config import Settings, AccessMode
from src.session.manager import SessionManager
from src.session.state import SessionState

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

from src.interpreter.executor import CodeExecutor

class ExecutionSandboxCLI:
    def __init__(self, session_manager: SessionManager, executor: CodeExecutor, settings: Settings):
        self.manager = session_manager
        self.executor = executor
        self.settings = settings
        self.current_user: Optional[str] = None
        self.current_conv: Optional[str] = None
        
        # Pre-defined users
        self.users = ["developer", "tester", "admin"]
        
    async def start(self):
        print(f"{Colors.HEADER}{Colors.BOLD}Execution Sandbox Playground{Colors.ENDC}")
        print("Interactive testing environment for AWS Bedrock Code Interpreter")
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
        
        # List existing conversations from storage
        # We need to access storage through the manager's access controller storage ref
        # Usually manager.storage is the way
        conversations = []
        try:
            conversations = await self.manager.storage.list_conversations(self.current_user)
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
        # Use asyncio.to_thread for input to not block the event loop (session monitor)
        return await asyncio.to_thread(input, prompt)

    async def _handle_command(self, cmd_line: str):
        parts = cmd_line.strip().split()
        cmd = parts[0].lower()
        args = parts[1:]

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

    def _print_help(self):
        print(f"\n{Colors.BOLD}Commands:{Colors.ENDC}")
        print("  session start [timeout_sec] [auto_terminate y/n]  Start a new session")
        print("  session stop                                      Terminates current session")
        print("  exec                                              Enter code execution mode")
        print("  files ls                                          List files in sandbox")
        print("  files upload <local_path>                         Upload file")
        print("  files download <remote_file>                      Download file")
        print("  status                                            Show session status")
        print("  switch                                            Switch user/conversation")
        print("  quit                                              Exit")

    async def _handle_session_command(self, args: list[str]):
        if not args:
            print("Usage: session <start|stop>")
            return
            
        subcmd = args[0].lower()
        
        if subcmd == "start":
            # Defaults
            timeout = self.settings.session_timeout_seconds
            auto_term = False
            
            # Interactive prompts if not specified
            if len(args) < 2:
                 t_input = input(f"Timeout seconds ({timeout}): ").strip()
                 if t_input:
                     timeout = int(t_input)
                 
                 a_input = input("Auto-terminate after execution? (y/N): ").strip().lower()
                 auto_term = a_input == 'y'
            
            try:
                print(f"Starting session (Timeout: {timeout}s)...")
                session = await self.manager.create_session(
                    user_id=self.current_user,
                    conv_id=self.current_conv,
                    access_mode=AccessMode.LOCAL 
                    # For playground we default to LOCAL, can add feature to switch later
                )
                print(f"{Colors.GREEN}Session Started!{Colors.ENDC}")
                print(f"ID: {session.session_id}")
                
                # Store auto-term pref in metadata so we can use it during exec
                session.metadata["auto_terminate_preference"] = auto_term
                
            except Exception as e:
                print(f"{Colors.FAIL}Failed to start session: {e}{Colors.ENDC}")

        elif subcmd == "stop":
            try:
                print("Stopping session...")
                await self.manager.terminate_session(self.current_user, self.current_conv, sync_files=True)
                print(f"{Colors.GREEN}Session Stopped.{Colors.ENDC}")
            except Exception as e:
                print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}")

    async def _handle_exec_command(self, args: list[str]):
        session = await self.manager.get_session(self.current_user, self.current_conv)
        if not session or not session.is_active:
            print(f"{Colors.WARNING}No active session. Use 'session start' first.{Colors.ENDC}")
            return

        print(f"{Colors.BLUE}Enter code (end with empty line):{Colors.ENDC}")
        code_lines = []
        while True:
            line = await self._get_input("... ")
            if not line:
                break
            code_lines.append(line)
        
        code = "\n".join(code_lines)
        if not code:
            return

        try:
            print("Executing...")
            result = await self.executor.execute(
                session_id=session.session_id,
                code=code
            )
            
            print(f"\n{Colors.BOLD}--- Output ---{Colors.ENDC}")
            print(result.output)
            
            if result.error:
                 print(f"{Colors.FAIL}--- Error ---{Colors.ENDC}")
                 print(result.error)
            
            if result.files_created:
                print(f"{Colors.CYAN}Created Files: {result.files_created}{Colors.ENDC}")

            # Auto-terminate check
            if session.metadata.get("auto_terminate_preference"):
                print(f"\n{Colors.WARNING}Auto-terminating session...{Colors.ENDC}")
                await self.manager.terminate_session(self.current_user, self.current_conv, sync_files=True)

        except Exception as e:
            print(f"{Colors.FAIL}Execution failed: {e}{Colors.ENDC}")

    async def _handle_file_command(self, args: list[str]):
        if not args:
            print("Usage: files <ls|upload|download>")
            return
            
        cmd = args[0].lower()
        session = await self.manager.get_session(self.current_user, self.current_conv)
        
        if cmd == "ls":
            if not session or not session.is_active:
                # If no session, list from local storage
                files = await self.manager.storage.list_files(self.current_user, self.current_conv)
                print(f"{Colors.BLUE}Local Files:{Colors.ENDC}")
            else:
                # List from interpreter
                print(f"{Colors.BLUE}Session Files:{Colors.ENDC}")
                files = await self.manager.list_files(self.current_user, self.current_conv)
            
            for f in files:
                print(f"- {f.name} ({f.size} bytes)")

        elif cmd == "upload":
            if len(args) < 2:
                print("Usage: files upload <local_path>")
                return
            path = args[1]
            try:
                # For playground ease, we read the local file from disk and pass content
                with open(path, "rb") as f:
                    content = f.read()
                filename = path.split("\\")[-1].split("/")[-1]
                
                await self.manager.upload_file(self.current_user, self.current_conv, filename, content)
                print(f"{Colors.GREEN}Uploaded {filename}{Colors.ENDC}")
            except Exception as e:
                print(f"{Colors.FAIL}Upload failed: {e}{Colors.ENDC}")

        elif cmd == "download":
            if len(args) < 2:
                print("Usage: files download <filename>")
                return
            filename = args[1]
            try:
                content = await self.manager.download_file(self.current_user, self.current_conv, filename)
                # Save to current dir
                with open(filename, "wb") as f:
                    f.write(content)
                print(f"{Colors.GREEN}Downloaded {filename} to current directory{Colors.ENDC}")
            except Exception as e:
                print(f"{Colors.FAIL}Download failed: {e}{Colors.ENDC}")

    async def _show_status(self):
        session = await self.manager.get_session(self.current_user, self.current_conv)
        print(f"\n{Colors.BOLD}Current Context:{Colors.ENDC}")
        print(f"User: {self.current_user}")
        print(f"Conv: {self.current_conv}")
        
        if session:
            print(f"Session ID: {session.session_id}")
            print(f"State: {session.state.value}")
            print(f"Created: {session.created_at}")
            print(f"Last Active: {session.last_activity_at}")
            print(f"Files: {len(session.files_uploaded) + len(session.files_created)}")
        else:
            print("No active session.")

    async def _cleanup(self):
        print("Cleaning up...")
        # Optional: terminate all sessions?
