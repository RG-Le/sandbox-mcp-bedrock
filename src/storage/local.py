"""Local filesystem storage backend."""

import hashlib
import os
import shutil
from datetime import datetime, timezone
from fnmatch import fnmatch
from pathlib import Path

import aiofiles
import aiofiles.os
import structlog

from ..config import Settings, get_settings
from .base import FileInfo, StorageBackend

logger = structlog.get_logger()


class LocalStorageBackend(StorageBackend):
    """Storage backend using local filesystem."""

    def __init__(self, settings: Settings | None = None) -> None:
        """Initialize local storage backend.

        Args:
            settings: Application settings
        """
        self.settings = settings or get_settings()
        self._base_path = self.settings.local_storage_path
        self._log = logger.bind(component="local_storage")

    async def initialize(self) -> None:
        """Initialize storage directory structure."""
        log = self._log.bind(base_path=str(self._base_path))
        log.info("Initializing local storage")

        # Create base directory structure
        users_path = self._base_path / "users"
        await aiofiles.os.makedirs(users_path, exist_ok=True)

        log.info("Local storage initialized")

    def _get_workspace_path(self, user_id: str, conv_id: str) -> Path:
        """Get the workspace path for a user's conversation."""
        # Sanitize IDs to prevent path traversal
        safe_user_id = self._sanitize_path_component(user_id)
        safe_conv_id = self._sanitize_path_component(conv_id)
        return self._base_path / "users" / safe_user_id / safe_conv_id / "workspace"

    def _get_user_path(self, user_id: str) -> Path:
        """Get the base path for a user."""
        safe_user_id = self._sanitize_path_component(user_id)
        return self._base_path / "users" / safe_user_id

    def _get_backup_path(self, user_id: str, conv_id: str) -> Path:
        """Get the backup path for a conversation."""
        safe_user_id = self._sanitize_path_component(user_id)
        safe_conv_id = self._sanitize_path_component(conv_id)
        return self._base_path / "users" / safe_user_id / safe_conv_id / ".backups"

    def _sanitize_path_component(self, component: str) -> str:
        """Sanitize a path component to prevent traversal attacks."""
        # Remove any path separators and dangerous characters
        safe = component.replace("/", "_").replace("\\", "_").replace("..", "_")
        # Remove leading/trailing dots and spaces
        safe = safe.strip(". ")
        return safe or "default"

    def _validate_path(self, user_id: str, conv_id: str, path: str) -> Path:
        """Validate and resolve a file path.

        Raises:
            ValueError: If path attempts traversal outside workspace
        """
        workspace = self._get_workspace_path(user_id, conv_id)
        full_path = (workspace / path).resolve()

        # Ensure path is within workspace
        try:
            full_path.relative_to(workspace.resolve())
        except ValueError:
            raise ValueError(f"Path traversal detected: {path}")

        return full_path

    async def _get_file_info(self, path: Path, relative_to: Path) -> FileInfo:
        """Create FileInfo from a path."""
        stat = await aiofiles.os.stat(path)

        # Calculate checksum for files (not directories)
        checksum = None
        if path.is_file():
            async with aiofiles.open(path, "rb") as f:
                content = await f.read()
                checksum = hashlib.sha256(content).hexdigest()[:16]

        return FileInfo(
            name=path.name,
            path=str(path.relative_to(relative_to)),
            size=stat.st_size,
            is_directory=path.is_dir(),
            modified_at=datetime.fromtimestamp(stat.st_mtime, timezone.utc),
            created_at=datetime.fromtimestamp(stat.st_ctime, timezone.utc),
            checksum=checksum,
        )

    # ========== File Operations ==========

    async def read_file(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bytes:
        """Read a file from storage."""
        file_path = self._validate_path(user_id, conv_id, path)

        if not file_path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        if file_path.is_dir():
            raise IsADirectoryError(f"Path is a directory: {path}")

        async with aiofiles.open(file_path, "rb") as f:
            return await f.read()

    async def write_file(
        self,
        user_id: str,
        conv_id: str,
        path: str,
        content: bytes,
        create_backup: bool = False,
    ) -> FileInfo:
        """Write a file to storage."""
        log = self._log.bind(user_id=user_id, conv_id=conv_id, path=path)

        # Check file size limit
        if len(content) > self.settings.max_file_size_bytes:
            raise ValueError(
                f"File size ({len(content)} bytes) exceeds limit "
                f"({self.settings.max_file_size_bytes} bytes)"
            )

        # Check if we can save this file
        can_save, reason = await self.can_save_file(user_id, conv_id, path, len(content))
        if not can_save:
            raise ValueError(f"Cannot save file: {reason}")

        file_path = self._validate_path(user_id, conv_id, path)

        # Create parent directories
        await aiofiles.os.makedirs(file_path.parent, exist_ok=True)

        # Create backup if requested and file exists
        if create_backup and file_path.exists():
            await self.create_backup(user_id, conv_id, path)
            log.debug("Created backup before overwrite")

        # Write file
        async with aiofiles.open(file_path, "wb") as f:
            await f.write(content)

        log.debug("File written", size=len(content))

        workspace = self._get_workspace_path(user_id, conv_id)
        return await self._get_file_info(file_path, workspace)

    async def delete_file(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bool:
        """Delete a file from storage."""
        file_path = self._validate_path(user_id, conv_id, path)

        if not file_path.exists():
            return False

        if file_path.is_dir():
            shutil.rmtree(file_path)
        else:
            await aiofiles.os.remove(file_path)

        self._log.debug("File deleted", path=path)
        return True

    async def file_exists(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bool:
        """Check if a file exists."""
        try:
            file_path = self._validate_path(user_id, conv_id, path)
            return file_path.exists()
        except ValueError:
            return False

    async def get_file_info(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> FileInfo | None:
        """Get information about a file."""
        try:
            file_path = self._validate_path(user_id, conv_id, path)
            if not file_path.exists():
                return None
            workspace = self._get_workspace_path(user_id, conv_id)
            return await self._get_file_info(file_path, workspace)
        except ValueError:
            return None

    # ========== Directory Operations ==========

    async def list_files(
        self,
        user_id: str,
        conv_id: str,
        path: str = "",
        recursive: bool = False,
    ) -> list[FileInfo]:
        """List files in a directory."""
        workspace = self._get_workspace_path(user_id, conv_id)
        target_path = self._validate_path(user_id, conv_id, path) if path else workspace

        if not target_path.exists():
            return []

        files = []

        if recursive:
            for root, dirs, filenames in os.walk(target_path):
                root_path = Path(root)
                # Skip backup directories
                dirs[:] = [d for d in dirs if not d.startswith(".")]

                for name in filenames:
                    if not name.startswith("."):
                        file_path = root_path / name
                        files.append(await self._get_file_info(file_path, workspace))
        else:
            for item in target_path.iterdir():
                if not item.name.startswith("."):
                    files.append(await self._get_file_info(item, workspace))

        return files

    async def list_conversations(self, user_id: str) -> list[str]:
        """List all conversations for a user."""
        user_path = self._get_user_path(user_id)

        if not user_path.exists():
            return []

        conversations = []
        for item in user_path.iterdir():
            if item.is_dir() and not item.name.startswith("."):
                conversations.append(item.name)

        return conversations

    async def create_directory(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bool:
        """Create a directory."""
        dir_path = self._validate_path(user_id, conv_id, path)

        if dir_path.exists():
            return False

        await aiofiles.os.makedirs(dir_path, exist_ok=True)
        return True

    # ========== Storage Limits ==========

    async def get_conversation_size(
        self,
        user_id: str,
        conv_id: str,
    ) -> int:
        """Get total size of a conversation's storage in bytes."""
        workspace = self._get_workspace_path(user_id, conv_id)

        if not workspace.exists():
            return 0

        total_size = 0
        for root, _, files in os.walk(workspace):
            for name in files:
                file_path = Path(root) / name
                total_size += file_path.stat().st_size

        return total_size

    async def get_user_size(self, user_id: str) -> int:
        """Get total size of a user's storage in bytes."""
        user_path = self._get_user_path(user_id)

        if not user_path.exists():
            return 0

        total_size = 0
        for root, _, files in os.walk(user_path):
            for name in files:
                # Skip backup files in calculation
                if ".backups" in root:
                    continue
                file_path = Path(root) / name
                total_size += file_path.stat().st_size

        return total_size

    async def can_save_file(
        self,
        user_id: str,
        conv_id: str,
        filename: str,
        size: int,
    ) -> tuple[bool, str | None]:
        """Check if a file can be saved within storage limits."""
        # Check file size limit
        if size > self.settings.max_file_size_bytes:
            return (
                False,
                f"File size ({size} bytes) exceeds max file size "
                f"({self.settings.max_file_size_bytes} bytes)",
            )

        # Check if file already exists (update case)
        existing_size = 0
        if await self.file_exists(user_id, conv_id, filename):
            info = await self.get_file_info(user_id, conv_id, filename)
            if info:
                existing_size = info.size

        # Check conversation size limit
        conv_size = await self.get_conversation_size(user_id, conv_id)
        new_conv_size = conv_size - existing_size + size
        if new_conv_size > self.settings.max_conversation_size_bytes:
            return (
                False,
                f"Conversation storage limit exceeded. Current: {conv_size}, "
                f"Limit: {self.settings.max_conversation_size_bytes}",
            )

        # Check user size limit
        user_size = await self.get_user_size(user_id)
        new_user_size = user_size - existing_size + size
        if new_user_size > self.settings.max_user_size_bytes:
            return (
                False,
                f"User storage limit exceeded. Current: {user_size}, "
                f"Limit: {self.settings.max_user_size_bytes}",
            )

        return (True, None)

    # ========== Search Operations ==========

    async def search_files(
        self,
        user_id: str,
        query: str,
        conv_id: str | None = None,
        file_types: list[str] | None = None,
        max_results: int = 50,
    ) -> list[FileInfo]:
        """Search for files matching criteria."""
        results = []

        # Determine search scope
        if conv_id:
            conversations = [conv_id]
        else:
            conversations = await self.list_conversations(user_id)

        for cid in conversations:
            files = await self.list_files(user_id, cid, recursive=True)

            for file_info in files:
                # Skip directories
                if file_info.is_directory:
                    continue

                # Check filename pattern
                if not fnmatch(file_info.name.lower(), query.lower()):
                    continue

                # Check file type filter
                if file_types:
                    ext = file_info.extension.lstrip(".")
                    if ext not in file_types:
                        continue

                # Add conversation info to metadata
                file_info.metadata["conversation_id"] = cid
                results.append(file_info)

                if len(results) >= max_results:
                    return results

        return results

    # ========== Backup Operations ==========

    async def create_backup(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> str | None:
        """Create a backup of a file."""
        source_path = self._validate_path(user_id, conv_id, path)

        if not source_path.exists():
            return None

        backup_dir = self._get_backup_path(user_id, conv_id)
        await aiofiles.os.makedirs(backup_dir, exist_ok=True)

        # Create timestamped backup name
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup_name = f"{source_path.stem}_{timestamp}{source_path.suffix}"
        backup_path = backup_dir / backup_name

        # Copy file
        shutil.copy2(source_path, backup_path)

        # Cleanup old backups (keep last 5)
        await self._cleanup_old_backups(backup_dir, source_path.stem, keep=5)

        return str(backup_path.relative_to(self._get_workspace_path(user_id, conv_id).parent))

    async def _cleanup_old_backups(
        self,
        backup_dir: Path,
        file_stem: str,
        keep: int = 5,
    ) -> None:
        """Remove old backups, keeping only the most recent ones."""
        if not backup_dir.exists():
            return

        # Find all backups for this file
        backups = sorted(
            [f for f in backup_dir.iterdir() if f.name.startswith(f"{file_stem}_")],
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )

        # Remove old backups
        for backup in backups[keep:]:
            await aiofiles.os.remove(backup)

    async def restore_backup(
        self,
        user_id: str,
        conv_id: str,
        backup_path: str,
        target_path: str,
    ) -> bool:
        """Restore a file from backup."""
        backup_dir = self._get_backup_path(user_id, conv_id)
        source = backup_dir / Path(backup_path).name

        if not source.exists():
            return False

        target = self._validate_path(user_id, conv_id, target_path)
        shutil.copy2(source, target)

        return True
