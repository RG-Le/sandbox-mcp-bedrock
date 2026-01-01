"""Session lifecycle management."""

import structlog
from typing import TYPE_CHECKING

from ..config import AccessMode, Settings, get_settings
from .state import SessionInfo, SessionRegistry, SessionState

if TYPE_CHECKING:
    from ..interpreter.client import CodeInterpreterClient
    from ..storage.base import StorageBackend

logger = structlog.get_logger()


class SessionManager:
    """Manages Code Interpreter session lifecycle."""

    def __init__(
        self,
        interpreter_client: "CodeInterpreterClient",
        storage: "StorageBackend",
        settings: Settings | None = None,
    ) -> None:
        """Initialize session manager.

        Args:
            interpreter_client: AWS Code Interpreter client
            storage: Storage backend for file operations
            settings: Application settings
        """
        self.interpreter = interpreter_client
        self.storage = storage
        self.settings = settings or get_settings()
        self.registry = SessionRegistry()
        self._log = logger.bind(component="session_manager")

    async def create_session(
        self,
        user_id: str,
        conv_id: str,
        access_mode: AccessMode = AccessMode.LOCAL,
    ) -> SessionInfo:
        """Create a new Code Interpreter session.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            access_mode: Initial access mode (local/global)

        Returns:
            SessionInfo for the created session

        Raises:
            ValueError: If session already exists for this user/conversation
            RuntimeError: If session creation fails
        """
        log = self._log.bind(user_id=user_id, conv_id=conv_id, access_mode=access_mode.value)

        # Check for existing session
        existing = self.registry.get(user_id, conv_id)
        if existing and existing.is_active:
            log.warning("Session already exists", session_id=existing.session_id)
            raise ValueError(f"Active session already exists for {user_id}:{conv_id}")

        log.info("Creating new session")

        try:
            # Start interpreter session (passes user_id and conv_id for mapping)
            aws_session = await self.interpreter.start_session(
                user_id=user_id,
                conv_id=conv_id,
                timeout_seconds=self.settings.session_timeout_seconds,
            )

            # Create session info
            session = SessionInfo(
                session_id=aws_session["sessionId"],
                user_id=user_id,
                conv_id=conv_id,
                access_mode=access_mode,
                code_interpreter_id="default",  # Using default AWS interpreter
            )
            session.state = SessionState.READY

            # Register session
            self.registry.register(session)

            log.info("Session created", session_id=session.session_id)

            # Upload initial files based on access mode
            await self._upload_initial_files(session)

            return session

        except Exception as e:
            log.error("Failed to create session", error=str(e))
            raise RuntimeError(f"Failed to create session: {e}") from e

    async def _upload_initial_files(self, session: SessionInfo) -> None:
        """Upload initial files to interpreter based on access mode.

        Args:
            session: Session to upload files for
        """
        log = self._log.bind(
            session_id=session.session_id,
            access_mode=session.access_mode.value,
        )

        if session.access_mode == AccessMode.LOCAL:
            # Upload files from current conversation workspace
            files = await self.storage.list_files(session.user_id, session.conv_id)
            log.info("Uploading local workspace files", file_count=len(files))

            for file_info in files:
                try:
                    content = await self.storage.read_file(
                        session.user_id,
                        session.conv_id,
                        file_info.path,
                    )
                    await self.interpreter.upload_file(
                        session.session_id,
                        file_info.name,
                        content,
                    )
                    session.add_uploaded_file(file_info.name)
                except Exception as e:
                    log.warning(
                        "Failed to upload file",
                        file=file_info.name,
                        error=str(e),
                    )

        else:  # GLOBAL mode
            # Don't upload all files - create a manifest instead
            log.info("Global mode: Creating file manifest instead of uploading all files")
            manifest = await self._create_file_manifest(session.user_id)

            # Upload manifest as a special file
            manifest_content = self._format_manifest(manifest)
            await self.interpreter.upload_file(
                session.session_id,
                "__workspace_manifest__.json",
                manifest_content.encode("utf-8"),
            )
            session.add_uploaded_file("__workspace_manifest__.json")

    async def _create_file_manifest(self, user_id: str) -> dict:
        """Create a manifest of all files available to a user.

        Args:
            user_id: User identifier

        Returns:
            Manifest dictionary with conversation -> files mapping
        """
        manifest = {"user_id": user_id, "conversations": {}}

        conversations = await self.storage.list_conversations(user_id)
        for conv_id in conversations:
            files = await self.storage.list_files(user_id, conv_id)
            manifest["conversations"][conv_id] = {
                "files": [
                    {
                        "name": f.name,
                        "path": f.path,
                        "size": f.size,
                        "modified": f.modified_at.isoformat() if f.modified_at else None,
                    }
                    for f in files
                ]
            }

        return manifest

    def _format_manifest(self, manifest: dict) -> str:
        """Format manifest as JSON string."""
        import json

        return json.dumps(manifest, indent=2)

    async def get_session(self, user_id: str, conv_id: str) -> SessionInfo | None:
        """Get an existing session.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier

        Returns:
            SessionInfo if found and active, None otherwise
        """
        session = self.registry.get(user_id, conv_id)
        if session and session.is_active:
            return session
        return None

    async def switch_mode(
        self,
        user_id: str,
        conv_id: str,
        new_mode: AccessMode,
    ) -> SessionInfo:
        """Switch access mode for a session.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            new_mode: New access mode

        Returns:
            Updated SessionInfo

        Raises:
            ValueError: If session not found
        """
        log = self._log.bind(user_id=user_id, conv_id=conv_id, new_mode=new_mode.value)

        session = self.registry.get(user_id, conv_id)
        if not session or not session.is_active:
            raise ValueError(f"No active session for {user_id}:{conv_id}")

        if session.access_mode == new_mode:
            log.info("Mode unchanged")
            return session

        old_mode = session.access_mode
        session.access_mode = new_mode
        log.info("Switched access mode", old_mode=old_mode.value)

        # If switching to global, upload manifest
        if new_mode == AccessMode.GLOBAL:
            manifest = await self._create_file_manifest(user_id)
            manifest_content = self._format_manifest(manifest)
            await self.interpreter.upload_file(
                session.session_id,
                "__workspace_manifest__.json",
                manifest_content.encode("utf-8"),
            )

        session.update_activity()
        return session

    async def terminate_session(
        self,
        user_id: str,
        conv_id: str,
        sync_files: bool = True,
    ) -> SessionInfo:
        """Terminate a session and optionally sync files.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            sync_files: Whether to sync files back to storage

        Returns:
            Final SessionInfo

        Raises:
            ValueError: If session not found
        """
        log = self._log.bind(user_id=user_id, conv_id=conv_id, sync_files=sync_files)

        session = self.registry.get(user_id, conv_id)
        if not session:
            raise ValueError(f"No session for {user_id}:{conv_id}")

        log.info("Terminating session", session_id=session.session_id)

        try:
            if sync_files and session.is_active:
                session.state = SessionState.SYNCING
                await self._sync_session_files(session)

            # Stop the interpreter session
            await self.interpreter.stop_session(session.session_id)
            session.state = SessionState.TERMINATED

        except Exception as e:
            log.error("Error during termination", error=str(e))
            session.state = SessionState.ERROR
            session.metadata["termination_error"] = str(e)

        finally:
            # Remove from registry
            self.registry.remove(user_id, conv_id)

        log.info("Session terminated", final_state=session.state.value)
        return session

    async def _sync_session_files(self, session: SessionInfo) -> None:
        """Sync files from interpreter back to storage.

        Args:
            session: Session to sync files from
        """
        log = self._log.bind(session_id=session.session_id)
        log.info("Syncing session files to storage")

        try:
            # Get list of files in interpreter
            interpreter_files = await self.interpreter.list_files(session.session_id)

            for file_info in interpreter_files:
                # Skip manifest file
                if file_info["name"].startswith("__"):
                    continue

                try:
                    # Check if file fits within limits
                    can_save, reason = await self.storage.can_save_file(
                        session.user_id,
                        session.conv_id,
                        file_info["name"],
                        file_info.get("size", 0),
                    )

                    if not can_save:
                        log.warning(
                            "Skipping file due to storage limits",
                            file=file_info["name"],
                            reason=reason,
                        )
                        continue

                    # Download and save file
                    content = await self.interpreter.download_file(
                        session.session_id,
                        file_info["name"],
                    )

                    await self.storage.write_file(
                        session.user_id,
                        session.conv_id,
                        file_info["name"],
                        content,
                        create_backup=True,
                    )

                    log.debug("Synced file", file=file_info["name"])

                except Exception as e:
                    log.warning(
                        "Failed to sync file",
                        file=file_info["name"],
                        error=str(e),
                    )

        except Exception as e:
            log.error("Failed to sync session files", error=str(e))
            raise

    async def get_or_create_session(
        self,
        user_id: str,
        conv_id: str,
        access_mode: AccessMode = AccessMode.LOCAL,
    ) -> SessionInfo:
        """Get existing session or create a new one.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            access_mode: Access mode for new session

        Returns:
            SessionInfo for existing or new session
        """
        existing = await self.get_session(user_id, conv_id)
        if existing:
            return existing
        return await self.create_session(user_id, conv_id, access_mode)

    def list_user_sessions(self, user_id: str) -> list[SessionInfo]:
        """List all active sessions for a user.

        Args:
            user_id: User identifier

        Returns:
            List of active sessions
        """
        return [s for s in self.registry.get_user_sessions(user_id) if s.is_active]

    async def cleanup_inactive_sessions(self) -> list[SessionInfo]:
        """Cleanup any inactive or stale sessions.

        Returns:
            List of cleaned up sessions
        """
        log = self._log
        cleaned = []

        for session in list(self.registry.sessions.values()):
            if not session.is_active:
                log.info(
                    "Cleaning up inactive session",
                    session_id=session.session_id,
                    state=session.state.value,
                )
                self.registry.remove(session.user_id, session.conv_id)
                cleaned.append(session)

        return cleaned
