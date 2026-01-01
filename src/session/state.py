"""Session state management."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from ..config import AccessMode


class SessionState(str, Enum):
    """Session lifecycle states."""

    INITIALIZING = "initializing"
    READY = "ready"
    EXECUTING = "executing"
    SYNCING = "syncing"
    TERMINATED = "terminated"
    ERROR = "error"


class SessionInfo(BaseModel):
    """Information about an active session."""

    # Identifiers
    session_id: str = Field(description="AWS Code Interpreter session ID")
    user_id: str = Field(description="User identifier")
    conv_id: str = Field(description="Conversation identifier")

    # Configuration
    access_mode: AccessMode = Field(
        default=AccessMode.LOCAL,
        description="Current access mode",
    )
    code_interpreter_id: str = Field(description="Code Interpreter resource ID")

    # State
    state: SessionState = Field(
        default=SessionState.INITIALIZING,
        description="Current session state",
    )

    # Timestamps
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Session creation time",
    )
    last_activity_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Last activity time",
    )

    # Tracking
    files_uploaded: list[str] = Field(
        default_factory=list,
        description="Files uploaded to interpreter",
    )
    files_created: list[str] = Field(
        default_factory=list,
        description="Files created in interpreter",
    )
    execution_count: int = Field(
        default=0,
        description="Number of code executions",
    )

    # Metadata
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Additional metadata",
    )

    def update_activity(self) -> None:
        """Update last activity timestamp."""
        self.last_activity_at = datetime.now(timezone.utc)

    def add_uploaded_file(self, filename: str) -> None:
        """Track an uploaded file."""
        if filename not in self.files_uploaded:
            self.files_uploaded.append(filename)
        self.update_activity()

    def add_created_file(self, filename: str) -> None:
        """Track a created file."""
        if filename not in self.files_created:
            self.files_created.append(filename)
        self.update_activity()

    def increment_execution(self) -> None:
        """Increment execution counter."""
        self.execution_count += 1
        self.update_activity()

    @property
    def is_active(self) -> bool:
        """Check if session is active."""
        return self.state in (
            SessionState.READY,
            SessionState.EXECUTING,
            SessionState.SYNCING,
        )

    @property
    def session_key(self) -> str:
        """Get unique session key (user_id:conv_id)."""
        return f"{self.user_id}:{self.conv_id}"


class SessionRegistry(BaseModel):
    """Registry of all active sessions."""

    sessions: dict[str, SessionInfo] = Field(
        default_factory=dict,
        description="Map of session_key to SessionInfo",
    )

    def register(self, session: SessionInfo) -> None:
        """Register a new session."""
        self.sessions[session.session_key] = session

    def get(self, user_id: str, conv_id: str) -> SessionInfo | None:
        """Get session by user and conversation ID."""
        key = f"{user_id}:{conv_id}"
        return self.sessions.get(key)

    def get_by_session_id(self, session_id: str) -> SessionInfo | None:
        """Get session by AWS session ID."""
        for session in self.sessions.values():
            if session.session_id == session_id:
                return session
        return None

    def get_user_sessions(self, user_id: str) -> list[SessionInfo]:
        """Get all sessions for a user."""
        return [s for s in self.sessions.values() if s.user_id == user_id]

    def remove(self, user_id: str, conv_id: str) -> SessionInfo | None:
        """Remove and return a session."""
        key = f"{user_id}:{conv_id}"
        return self.sessions.pop(key, None)

    def remove_by_session_id(self, session_id: str) -> SessionInfo | None:
        """Remove session by AWS session ID."""
        session = self.get_by_session_id(session_id)
        if session:
            return self.remove(session.user_id, session.conv_id)
        return None
