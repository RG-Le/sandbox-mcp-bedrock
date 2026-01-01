"""AWS Bedrock AgentCore Code Interpreter client.

This client manages sessions on the default AWS Bedrock AgentCore Code Interpreter.
It does NOT create Code Interpreter resources - it uses the default one provided by AWS.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import cached_property
from typing import Any
import uuid

import boto3
import structlog

from ..config import Settings, get_settings

logger = structlog.get_logger()


@dataclass
class SessionMapping:
    """Maps a session to user and conversation context."""
    
    session_id: str
    user_id: str
    conv_id: str
    session_name: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    
    @property
    def key(self) -> str:
        """Get unique key for this mapping."""
        return f"{self.user_id}:{self.conv_id}"


class CodeInterpreterClient:
    """Client for AWS Bedrock AgentCore Code Interpreter.
    
    This client:
    - Uses the default AWS Code Interpreter (does NOT create resources)
    - Creates and manages sessions
    - Maintains mapping from sessions to user_id/conv_id
    """

    def __init__(self, settings: Settings | None = None) -> None:
        """Initialize the Code Interpreter client.

        Args:
            settings: Application settings
        """
        self.settings = settings or get_settings()
        self._log = logger.bind(component="code_interpreter_client")
        
        # Session mappings: session_id -> SessionMapping
        self._session_mappings: dict[str, SessionMapping] = {}
        # Reverse mapping: "user_id:conv_id" -> session_id
        self._context_to_session: dict[str, str] = {}

    @cached_property
    def _bedrock_client(self) -> Any:
        """Get boto3 bedrock-agentcore client for Code Interpreter."""
        return boto3.client(
            "bedrock-agentcore",
            region_name=self.settings.aws_region,
            aws_access_key_id=self.settings.aws_access_key_id or None,
            aws_secret_access_key=self.settings.aws_secret_access_key or None,
        )

    async def initialize(self) -> None:
        """Initialize the client.
        
        This is a no-op since we use the default Code Interpreter.
        Kept for API compatibility.
        """
        self._log.info("Code Interpreter client initialized (using default interpreter)")

    def get_session_for_context(self, user_id: str, conv_id: str) -> str | None:
        """Get existing session ID for a user/conversation context.
        
        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            
        Returns:
            Session ID if exists, None otherwise
        """
        key = f"{user_id}:{conv_id}"
        return self._context_to_session.get(key)

    def get_session_mapping(self, session_id: str) -> SessionMapping | None:
        """Get the mapping info for a session.
        
        Args:
            session_id: Session identifier
            
        Returns:
            SessionMapping if found, None otherwise
        """
        return self._session_mappings.get(session_id)

    async def start_session(
        self,
        user_id: str,
        conv_id: str,
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Start a new interpreter session.

        Args:
            user_id: User identifier (for mapping)
            conv_id: Conversation identifier (for mapping)
            timeout_seconds: Session timeout in seconds

        Returns:
            Session information including sessionId

        Raises:
            RuntimeError: If session creation fails
        """
        log = self._log.bind(user_id=user_id, conv_id=conv_id)
        log.info("Starting interpreter session")

        try:
            # Generate a unique name for the session
            session_name = f"sess-{uuid.uuid4().hex[:20]}"
            
            params = {
                "codeInterpreterIdentifier": self.settings.code_interpreter_id,
                "name": session_name,
            }

            if timeout_seconds:
                params["sessionTimeoutSeconds"] = timeout_seconds

            response = await asyncio.to_thread(
                self._bedrock_client.start_code_interpreter_session,
                **params,
            )

            session_id = response["sessionId"]
            
            # Store the mapping
            mapping = SessionMapping(
                session_id=session_id,
                user_id=user_id,
                conv_id=conv_id,
                session_name=session_name,
            )
            self._session_mappings[session_id] = mapping
            self._context_to_session[mapping.key] = session_id

            log.info("Session started", session_id=session_id, session_name=session_name)
            return response

        except Exception as e:
            log.error("Failed to start session", error=str(e))
            raise RuntimeError(f"Failed to start session: {e}") from e

    async def stop_session(self, session_id: str) -> dict[str, Any]:
        """Stop an interpreter session.

        Args:
            session_id: Session to stop

        Returns:
            Stop response

        Raises:
            RuntimeError: If stop fails
        """
        log = self._log.bind(session_id=session_id)
        log.info("Stopping interpreter session")

        try:
            response = await asyncio.to_thread(
                self._bedrock_client.stop_code_interpreter_session,
                codeInterpreterIdentifier=self.settings.code_interpreter_id,
                sessionId=session_id,
            )

            # Remove mappings
            mapping = self._session_mappings.pop(session_id, None)
            if mapping:
                self._context_to_session.pop(mapping.key, None)

            log.info("Session stopped")
            return response

        except Exception as e:
            log.error("Failed to stop session", error=str(e))
            raise RuntimeError(f"Failed to stop session: {e}") from e

    async def invoke(
        self,
        session_id: str,
        code: str,
        language: str = "python",
    ) -> dict[str, Any]:
        """Execute code in an interpreter session.

        Args:
            session_id: Session to execute in
            code: Code to execute
            language: Programming language (python, javascript, typescript)

        Returns:
            Execution results

        Raises:
            RuntimeError: If execution fails
        """
        log = self._log.bind(session_id=session_id, language=language)
        log.debug("Invoking code interpreter", code_length=len(code))

        try:
            response = await asyncio.to_thread(
                self._bedrock_client.invoke_code_interpreter,
                codeInterpreterIdentifier=self.settings.code_interpreter_id,
                sessionId=session_id,
                name="executeCode",
                arguments={
                    "code": code,
                    "language": language,
                },
            )

            log.debug("Code execution complete")
            return response

        except Exception as e:
            log.error("Failed to execute code", error=str(e))
            raise RuntimeError(f"Failed to execute code: {e}") from e

    async def upload_file(
        self,
        session_id: str,
        filename: str,
        content: bytes,
    ) -> dict[str, Any]:
        """Upload a file to the interpreter session.

        Args:
            session_id: Session to upload to
            filename: Name for the file
            content: File content

        Returns:
            Upload response

        Raises:
            RuntimeError: If upload fails
        """
        log = self._log.bind(session_id=session_id, filename=filename, size=len(content))
        log.debug("Uploading file to interpreter")

        try:
            response = await asyncio.to_thread(
                self._bedrock_client.invoke_code_interpreter,
                codeInterpreterIdentifier=self.settings.code_interpreter_id,
                sessionId=session_id,
                name="writeFiles",
                arguments={
                    "files": [
                        {
                            "name": filename,
                            "content": content,
                        }
                    ]
                },
            )

            log.debug("File uploaded")
            return response

        except Exception as e:
            log.error("Failed to upload file", error=str(e))
            raise RuntimeError(f"Failed to upload file: {e}") from e

    async def download_file(
        self,
        session_id: str,
        filename: str,
    ) -> bytes:
        """Download a file from the interpreter session.

        Args:
            session_id: Session to download from
            filename: Name of the file

        Returns:
            File content as bytes

        Raises:
            RuntimeError: If download fails
        """
        log = self._log.bind(session_id=session_id, filename=filename)
        log.debug("Downloading file from interpreter")

        try:
            response = await asyncio.to_thread(
                self._bedrock_client.invoke_code_interpreter,
                codeInterpreterIdentifier=self.settings.code_interpreter_id,
                sessionId=session_id,
                name="readFiles",
                arguments={
                    "files": [{"name": filename}]
                },
            )

            # Extract file content from response
            files = response.get("files", [])
            if not files:
                raise RuntimeError(f"File not found: {filename}")

            content = files[0].get("content", b"")
            log.debug("File downloaded", size=len(content))
            return content

        except Exception as e:
            log.error("Failed to download file", error=str(e))
            raise RuntimeError(f"Failed to download file: {e}") from e

    async def list_files(self, session_id: str) -> list[dict[str, Any]]:
        """List files in the interpreter session.

        Args:
            session_id: Session to list files from

        Returns:
            List of file information dictionaries

        Raises:
            RuntimeError: If listing fails
        """
        log = self._log.bind(session_id=session_id)
        log.debug("Listing files in interpreter")

        try:
            response = await asyncio.to_thread(
                self._bedrock_client.invoke_code_interpreter,
                codeInterpreterIdentifier=self.settings.code_interpreter_id,
                sessionId=session_id,
                name="listFiles",
                arguments={},
            )

            files = response.get("files", [])
            log.debug("Files listed", count=len(files))
            return files

        except Exception as e:
            log.error("Failed to list files", error=str(e))
            raise RuntimeError(f"Failed to list files: {e}") from e

    async def remove_file(self, session_id: str, filename: str) -> dict[str, Any]:
        """Remove a file from the interpreter session.

        Args:
            session_id: Session to remove file from
            filename: Name of the file to remove

        Returns:
            Remove response

        Raises:
            RuntimeError: If removal fails
        """
        log = self._log.bind(session_id=session_id, filename=filename)
        log.debug("Removing file from interpreter")

        try:
            response = await asyncio.to_thread(
                self._bedrock_client.invoke_code_interpreter,
                codeInterpreterIdentifier=self.settings.code_interpreter_id,
                sessionId=session_id,
                name="removeFiles",
                arguments={
                    "files": [{"name": filename}]
                },
            )

            log.debug("File removed")
            return response

        except Exception as e:
            log.error("Failed to remove file", error=str(e))
            raise RuntimeError(f"Failed to remove file: {e}") from e

    async def get_session_status(self, session_id: str) -> dict[str, Any]:
        """Get status of an interpreter session.

        Args:
            session_id: Session to check

        Returns:
            Session status information

        Raises:
            RuntimeError: If status check fails
        """
        log = self._log.bind(session_id=session_id)
        log.debug("Getting session status")

        try:
            response = await asyncio.to_thread(
                self._bedrock_client.get_code_interpreter_session,
                codeInterpreterIdentifier=self.settings.code_interpreter_id,
                sessionId=session_id,
            )

            return response

        except Exception as e:
            log.error("Failed to get session status", error=str(e))
            raise RuntimeError(f"Failed to get session status: {e}") from e

    def list_active_sessions(self) -> list[SessionMapping]:
        """List all active session mappings.
        
        Returns:
            List of SessionMapping objects
        """
        return list(self._session_mappings.values())

    def get_sessions_for_user(self, user_id: str) -> list[SessionMapping]:
        """Get all sessions for a specific user.
        
        Args:
            user_id: User identifier
            
        Returns:
            List of SessionMapping objects for the user
        """
        return [m for m in self._session_mappings.values() if m.user_id == user_id]
