"""Access control enforcement."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

import structlog

from .modes import AccessContext, AccessMode

if TYPE_CHECKING:
    from ..storage.base import StorageBackend

logger = structlog.get_logger()


@dataclass
class AccessDecision:
    """Result of an access control check."""

    allowed: bool
    reason: str = ""
    context: AccessContext | None = None


class AccessController:
    """Enforces access control policies.

    This controller is the central point for all access control decisions.
    It enforces:
    - User-level isolation (no cross-user access)
    - Conversation-level isolation in local mode
    - Cross-conversation access in global mode (same user only)
    """

    def __init__(self, storage: "StorageBackend") -> None:
        """Initialize access controller.

        Args:
            storage: Storage backend for verification
        """
        self.storage = storage
        self._log = logger.bind(component="access_controller")

    def validate_context(self, context: AccessContext) -> AccessDecision:
        """Validate an access context.

        Args:
            context: The access context to validate

        Returns:
            AccessDecision indicating if context is valid
        """
        # Check required fields
        if not context.user_id:
            return AccessDecision(
                allowed=False,
                reason="Missing user_id",
                context=context,
            )

        if not context.conv_id:
            return AccessDecision(
                allowed=False,
                reason="Missing conv_id",
                context=context,
            )

        # Sanitize IDs (prevent path traversal)
        if ".." in context.user_id or "/" in context.user_id or "\\" in context.user_id:
            return AccessDecision(
                allowed=False,
                reason="Invalid user_id format",
                context=context,
            )

        if ".." in context.conv_id or "/" in context.conv_id or "\\" in context.conv_id:
            return AccessDecision(
                allowed=False,
                reason="Invalid conv_id format",
                context=context,
            )

        return AccessDecision(
            allowed=True,
            reason="Context validated",
            context=context,
        )

    async def check_file_access(
        self,
        context: AccessContext,
        target_conv_id: str,
        file_path: str,
        operation: str = "read",
    ) -> AccessDecision:
        """Check if a file access operation is allowed.

        Args:
            context: The access context
            target_conv_id: The conversation containing the file
            file_path: Path to the file
            operation: Type of operation (read, write, delete)

        Returns:
            AccessDecision indicating if access is allowed
        """
        log = self._log.bind(
            user_id=context.user_id,
            source_conv=context.conv_id,
            target_conv=target_conv_id,
            file_path=file_path,
            operation=operation,
            mode=context.mode.value,
        )

        # Validate context first
        context_check = self.validate_context(context)
        if not context_check.allowed:
            return context_check

        # Same conversation - always allowed
        if target_conv_id == context.conv_id:
            log.debug("Access allowed: same conversation")
            return AccessDecision(
                allowed=True,
                reason="Same conversation access",
                context=context,
            )

        # Different conversation - check mode
        if context.mode == AccessMode.LOCAL:
            log.warning("Access denied: local mode cross-conversation")
            return AccessDecision(
                allowed=False,
                reason="Cross-conversation access not allowed in local mode",
                context=context,
            )

        # Global mode - allow cross-conversation read only
        if context.mode == AccessMode.GLOBAL:
            if operation in ("write", "delete"):
                log.warning("Access denied: global mode write to other conversation")
                return AccessDecision(
                    allowed=False,
                    reason="Write operations only allowed in current conversation",
                    context=context,
                )

            # Verify target conversation belongs to same user
            user_convs = await self.storage.list_conversations(context.user_id)
            if target_conv_id not in user_convs:
                log.warning("Access denied: conversation not found for user")
                return AccessDecision(
                    allowed=False,
                    reason="Conversation not found or not accessible",
                    context=context,
                )

            log.debug("Access allowed: global mode read")
            return AccessDecision(
                allowed=True,
                reason="Global mode cross-conversation read allowed",
                context=context,
            )

        return AccessDecision(
            allowed=False,
            reason="Unknown access mode",
            context=context,
        )

    async def check_search_scope(
        self,
        context: AccessContext,
    ) -> tuple[bool, list[str]]:
        """Get the allowed search scope for a context.

        Args:
            context: The access context

        Returns:
            Tuple of (is_allowed, list_of_conversation_ids)
        """
        # Validate context
        context_check = self.validate_context(context)
        if not context_check.allowed:
            return (False, [])

        if context.mode == AccessMode.LOCAL:
            # Only current conversation
            return (True, [context.conv_id])

        elif context.mode == AccessMode.GLOBAL:
            # All user conversations
            convs = await self.storage.list_conversations(context.user_id)
            return (True, convs)

        return (False, [])

    async def can_load_file_to_session(
        self,
        context: AccessContext,
        source_conv_id: str,
        file_path: str,
    ) -> AccessDecision:
        """Check if a file can be loaded into the current session.

        This is used in global mode to load files from other conversations.

        Args:
            context: The access context
            source_conv_id: Conversation containing the file
            file_path: Path to the file

        Returns:
            AccessDecision indicating if loading is allowed
        """
        # Must be in an active session
        if not context.session_id:
            return AccessDecision(
                allowed=False,
                reason="No active session",
                context=context,
            )

        # Check read access to source file
        return await self.check_file_access(
            context=context,
            target_conv_id=source_conv_id,
            file_path=file_path,
            operation="read",
        )

    def require_mode(
        self,
        context: AccessContext,
        required_mode: AccessMode,
    ) -> AccessDecision:
        """Check if context has the required mode.

        Args:
            context: The access context
            required_mode: The required access mode

        Returns:
            AccessDecision indicating if mode matches
        """
        if context.mode != required_mode:
            return AccessDecision(
                allowed=False,
                reason=f"Operation requires {required_mode.value} mode",
                context=context,
            )

        return AccessDecision(
            allowed=True,
            reason="Mode requirement satisfied",
            context=context,
        )
