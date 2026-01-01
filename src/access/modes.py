"""Access mode definitions and context."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class AccessMode(str, Enum):
    """Access mode for file operations."""

    LOCAL = "local"  # Only current conversation
    GLOBAL = "global"  # All user conversations


@dataclass
class AccessContext:
    """Context for access control decisions.

    This context is passed to all tools and validated by the access controller.
    """

    # Required identifiers
    user_id: str
    conv_id: str

    # Access mode
    mode: AccessMode = AccessMode.LOCAL

    # Session info (set after session is created)
    session_id: str | None = None

    # Request metadata
    request_id: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    # Additional context
    metadata: dict[str, Any] = field(default_factory=dict)

    def with_mode(self, mode: AccessMode) -> "AccessContext":
        """Create a new context with a different mode."""
        return AccessContext(
            user_id=self.user_id,
            conv_id=self.conv_id,
            mode=mode,
            session_id=self.session_id,
            request_id=self.request_id,
            timestamp=self.timestamp,
            metadata=self.metadata.copy(),
        )

    def with_session(self, session_id: str) -> "AccessContext":
        """Create a new context with a session ID."""
        return AccessContext(
            user_id=self.user_id,
            conv_id=self.conv_id,
            mode=self.mode,
            session_id=session_id,
            request_id=self.request_id,
            timestamp=self.timestamp,
            metadata=self.metadata.copy(),
        )

    @property
    def is_global(self) -> bool:
        """Check if in global access mode."""
        return self.mode == AccessMode.GLOBAL

    @property
    def is_local(self) -> bool:
        """Check if in local access mode."""
        return self.mode == AccessMode.LOCAL

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "user_id": self.user_id,
            "conv_id": self.conv_id,
            "mode": self.mode.value,
            "session_id": self.session_id,
            "request_id": self.request_id,
            "timestamp": self.timestamp.isoformat(),
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AccessContext":
        """Create from dictionary."""
        return cls(
            user_id=data["user_id"],
            conv_id=data["conv_id"],
            mode=AccessMode(data.get("mode", "local")),
            session_id=data.get("session_id"),
            request_id=data.get("request_id"),
            timestamp=datetime.fromisoformat(data["timestamp"])
            if "timestamp" in data
            else datetime.now(timezone.utc),
            metadata=data.get("metadata", {}),
        )
