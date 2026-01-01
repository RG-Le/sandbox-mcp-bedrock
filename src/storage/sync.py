"""File synchronization between interpreter and storage."""

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from ..interpreter.client import CodeInterpreterClient
    from .base import StorageBackend

logger = structlog.get_logger()


class SyncAction(str, Enum):
    """Type of sync action to perform."""

    UPLOAD = "upload"  # Storage -> Interpreter
    DOWNLOAD = "download"  # Interpreter -> Storage
    SKIP = "skip"  # No action needed
    CONFLICT = "conflict"  # Manual resolution needed


@dataclass
class SyncItem:
    """An item to be synchronized."""

    filename: str
    action: SyncAction
    source_size: int = 0
    target_size: int = 0
    source_modified: datetime | None = None
    target_modified: datetime | None = None
    reason: str = ""


@dataclass
class SyncResult:
    """Result of a synchronization operation."""

    items_synced: int = 0
    items_skipped: int = 0
    items_failed: int = 0
    bytes_transferred: int = 0
    sync_items: list[SyncItem] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        """Check if sync was successful (no failures)."""
        return self.items_failed == 0


class FileSynchronizer:
    """Synchronizes files between Code Interpreter sessions and storage."""

    def __init__(
        self,
        interpreter: "CodeInterpreterClient",
        storage: "StorageBackend",
    ) -> None:
        """Initialize synchronizer.

        Args:
            interpreter: Code Interpreter client
            storage: Storage backend
        """
        self.interpreter = interpreter
        self.storage = storage
        self._log = logger.bind(component="file_synchronizer")

    async def sync_to_interpreter(
        self,
        session_id: str,
        user_id: str,
        conv_id: str,
        files: list[str] | None = None,
    ) -> SyncResult:
        """Sync files from storage to interpreter.

        Args:
            session_id: Interpreter session ID
            user_id: User identifier
            conv_id: Conversation identifier
            files: Optional list of specific files to sync

        Returns:
            SyncResult with sync details
        """
        log = self._log.bind(session_id=session_id, user_id=user_id, conv_id=conv_id)
        log.info("Syncing files to interpreter")

        result = SyncResult()

        try:
            # Get files from storage
            if files:
                storage_files = [
                    await self.storage.get_file_info(user_id, conv_id, f)
                    for f in files
                ]
                storage_files = [f for f in storage_files if f is not None]
            else:
                storage_files = await self.storage.list_files(user_id, conv_id, recursive=True)

            # Get files already in interpreter
            interpreter_files = await self.interpreter.list_files(session_id)
            interpreter_names = {f["name"] for f in interpreter_files}

            for file_info in storage_files:
                if file_info.is_directory:
                    continue

                sync_item = SyncItem(
                    filename=file_info.name,
                    action=SyncAction.UPLOAD,
                    source_size=file_info.size,
                    source_modified=file_info.modified_at,
                )

                try:
                    # Check if already exists in interpreter
                    if file_info.name in interpreter_names:
                        sync_item.action = SyncAction.SKIP
                        sync_item.reason = "Already exists in interpreter"
                        result.items_skipped += 1
                    else:
                        # Read and upload file
                        content = await self.storage.read_file(
                            user_id, conv_id, file_info.path
                        )
                        await self.interpreter.upload_file(
                            session_id, file_info.name, content
                        )
                        result.items_synced += 1
                        result.bytes_transferred += len(content)
                        sync_item.reason = "Uploaded to interpreter"

                except Exception as e:
                    sync_item.action = SyncAction.SKIP
                    sync_item.reason = f"Error: {e}"
                    result.items_failed += 1
                    result.errors.append(f"{file_info.name}: {e}")

                result.sync_items.append(sync_item)

        except Exception as e:
            log.error("Sync to interpreter failed", error=str(e))
            result.errors.append(f"Sync failed: {e}")

        log.info(
            "Sync to interpreter complete",
            synced=result.items_synced,
            skipped=result.items_skipped,
            failed=result.items_failed,
        )
        return result

    async def sync_from_interpreter(
        self,
        session_id: str,
        user_id: str,
        conv_id: str,
        overwrite: bool = False,
    ) -> SyncResult:
        """Sync files from interpreter to storage.

        Args:
            session_id: Interpreter session ID
            user_id: User identifier
            conv_id: Conversation identifier
            overwrite: Whether to overwrite existing files

        Returns:
            SyncResult with sync details
        """
        log = self._log.bind(session_id=session_id, user_id=user_id, conv_id=conv_id)
        log.info("Syncing files from interpreter")

        result = SyncResult()

        try:
            # Get files from interpreter
            interpreter_files = await self.interpreter.list_files(session_id)

            for file_info in interpreter_files:
                filename = file_info["name"]

                # Skip system files
                if filename.startswith("__"):
                    continue

                sync_item = SyncItem(
                    filename=filename,
                    action=SyncAction.DOWNLOAD,
                    source_size=file_info.get("size", 0),
                )

                try:
                    # Check storage limits
                    file_size = file_info.get("size", 0)
                    can_save, reason = await self.storage.can_save_file(
                        user_id, conv_id, filename, file_size
                    )

                    if not can_save:
                        sync_item.action = SyncAction.SKIP
                        sync_item.reason = reason or "Storage limit exceeded"
                        result.items_skipped += 1
                        result.sync_items.append(sync_item)
                        continue

                    # Check if file exists in storage
                    existing = await self.storage.get_file_info(user_id, conv_id, filename)

                    if existing and not overwrite:
                        # Compare checksums to decide
                        content = await self.interpreter.download_file(session_id, filename)
                        new_checksum = hashlib.sha256(content).hexdigest()[:16]

                        if existing.checksum == new_checksum:
                            sync_item.action = SyncAction.SKIP
                            sync_item.reason = "Identical content"
                            result.items_skipped += 1
                        else:
                            # Different content - download with backup
                            await self.storage.write_file(
                                user_id, conv_id, filename, content, create_backup=True
                            )
                            result.items_synced += 1
                            result.bytes_transferred += len(content)
                            sync_item.reason = "Updated (backup created)"
                    else:
                        # New file or overwrite mode
                        content = await self.interpreter.download_file(session_id, filename)
                        await self.storage.write_file(
                            user_id, conv_id, filename, content, create_backup=bool(existing)
                        )
                        result.items_synced += 1
                        result.bytes_transferred += len(content)
                        sync_item.reason = "Downloaded"

                except Exception as e:
                    sync_item.action = SyncAction.SKIP
                    sync_item.reason = f"Error: {e}"
                    result.items_failed += 1
                    result.errors.append(f"{filename}: {e}")

                result.sync_items.append(sync_item)

        except Exception as e:
            log.error("Sync from interpreter failed", error=str(e))
            result.errors.append(f"Sync failed: {e}")

        log.info(
            "Sync from interpreter complete",
            synced=result.items_synced,
            skipped=result.items_skipped,
            failed=result.items_failed,
        )
        return result

    async def get_sync_plan(
        self,
        session_id: str,
        user_id: str,
        conv_id: str,
    ) -> list[SyncItem]:
        """Get a sync plan without executing it.

        Args:
            session_id: Interpreter session ID
            user_id: User identifier
            conv_id: Conversation identifier

        Returns:
            List of SyncItems describing planned actions
        """
        plan = []

        # Get files from both sources
        storage_files = await self.storage.list_files(user_id, conv_id, recursive=True)
        interpreter_files = await self.interpreter.list_files(session_id)

        storage_by_name = {f.name: f for f in storage_files if not f.is_directory}
        interpreter_by_name = {f["name"]: f for f in interpreter_files}

        # Files only in storage -> need upload
        for name, file_info in storage_by_name.items():
            if name not in interpreter_by_name:
                plan.append(
                    SyncItem(
                        filename=name,
                        action=SyncAction.UPLOAD,
                        source_size=file_info.size,
                        source_modified=file_info.modified_at,
                        reason="Only in storage",
                    )
                )

        # Files only in interpreter -> need download
        for name, file_info in interpreter_by_name.items():
            if name.startswith("__"):
                continue

            if name not in storage_by_name:
                plan.append(
                    SyncItem(
                        filename=name,
                        action=SyncAction.DOWNLOAD,
                        source_size=file_info.get("size", 0),
                        reason="Only in interpreter",
                    )
                )

        # Files in both -> check for conflicts
        for name in set(storage_by_name.keys()) & set(interpreter_by_name.keys()):
            storage_file = storage_by_name[name]
            interp_file = interpreter_by_name[name]

            # Size comparison as simple conflict detection
            if storage_file.size != interp_file.get("size", 0):
                plan.append(
                    SyncItem(
                        filename=name,
                        action=SyncAction.CONFLICT,
                        source_size=storage_file.size,
                        target_size=interp_file.get("size", 0),
                        source_modified=storage_file.modified_at,
                        reason="Different sizes in storage and interpreter",
                    )
                )

        return plan
