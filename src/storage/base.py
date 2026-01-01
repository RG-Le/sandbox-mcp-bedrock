"""Abstract storage backend interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass
class FileInfo:
    """Information about a file in storage."""

    name: str
    path: str
    size: int
    is_directory: bool = False
    modified_at: datetime | None = None
    created_at: datetime | None = None
    checksum: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def extension(self) -> str:
        """Get file extension."""
        return Path(self.name).suffix.lower()

    @property
    def size_mb(self) -> float:
        """Get size in megabytes."""
        return self.size / (1024 * 1024)


class StorageBackend(ABC):
    """Abstract base class for storage backends."""

    @abstractmethod
    async def initialize(self) -> None:
        """Initialize the storage backend."""
        pass

    # ========== File Operations ==========

    @abstractmethod
    async def read_file(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bytes:
        """Read a file from storage.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            path: Relative path to file within workspace

        Returns:
            File content as bytes

        Raises:
            FileNotFoundError: If file doesn't exist
            PermissionError: If access is denied
        """
        pass

    @abstractmethod
    async def write_file(
        self,
        user_id: str,
        conv_id: str,
        path: str,
        content: bytes,
        create_backup: bool = False,
    ) -> FileInfo:
        """Write a file to storage.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            path: Relative path to file within workspace
            content: File content
            create_backup: Whether to backup existing file

        Returns:
            FileInfo for the written file

        Raises:
            PermissionError: If access is denied
            ValueError: If file exceeds size limits
        """
        pass

    @abstractmethod
    async def delete_file(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bool:
        """Delete a file from storage.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            path: Relative path to file within workspace

        Returns:
            True if file was deleted, False if it didn't exist

        Raises:
            PermissionError: If access is denied
        """
        pass

    @abstractmethod
    async def file_exists(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bool:
        """Check if a file exists.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            path: Relative path to file within workspace

        Returns:
            True if file exists
        """
        pass

    @abstractmethod
    async def get_file_info(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> FileInfo | None:
        """Get information about a file.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            path: Relative path to file within workspace

        Returns:
            FileInfo if file exists, None otherwise
        """
        pass

    # ========== Directory Operations ==========

    @abstractmethod
    async def list_files(
        self,
        user_id: str,
        conv_id: str,
        path: str = "",
        recursive: bool = False,
    ) -> list[FileInfo]:
        """List files in a directory.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            path: Relative path to directory (empty for workspace root)
            recursive: Whether to list recursively

        Returns:
            List of FileInfo objects
        """
        pass

    @abstractmethod
    async def list_conversations(self, user_id: str) -> list[str]:
        """List all conversations for a user.

        Args:
            user_id: User identifier

        Returns:
            List of conversation IDs
        """
        pass

    @abstractmethod
    async def create_directory(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bool:
        """Create a directory.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            path: Relative path to directory

        Returns:
            True if created, False if already exists
        """
        pass

    # ========== Storage Limits ==========

    @abstractmethod
    async def get_conversation_size(
        self,
        user_id: str,
        conv_id: str,
    ) -> int:
        """Get total size of a conversation's storage in bytes.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier

        Returns:
            Total size in bytes
        """
        pass

    @abstractmethod
    async def get_user_size(self, user_id: str) -> int:
        """Get total size of a user's storage in bytes.

        Args:
            user_id: User identifier

        Returns:
            Total size in bytes
        """
        pass

    @abstractmethod
    async def can_save_file(
        self,
        user_id: str,
        conv_id: str,
        filename: str,
        size: int,
    ) -> tuple[bool, str | None]:
        """Check if a file can be saved within storage limits.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            filename: Name of file to save
            size: Size of file in bytes

        Returns:
            Tuple of (can_save, reason_if_not)
        """
        pass

    # ========== Search Operations ==========

    @abstractmethod
    async def search_files(
        self,
        user_id: str,
        query: str,
        conv_id: str | None = None,
        file_types: list[str] | None = None,
        max_results: int = 50,
    ) -> list[FileInfo]:
        """Search for files matching criteria.

        Args:
            user_id: User identifier
            query: Search query (filename pattern)
            conv_id: Optional conversation to limit search
            file_types: Optional list of extensions to filter
            max_results: Maximum results to return

        Returns:
            List of matching FileInfo objects
        """
        pass

    # ========== Backup Operations ==========

    @abstractmethod
    async def create_backup(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> str | None:
        """Create a backup of a file.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            path: Path to file to backup

        Returns:
            Backup path if created, None if file doesn't exist
        """
        pass

    @abstractmethod
    async def restore_backup(
        self,
        user_id: str,
        conv_id: str,
        backup_path: str,
        target_path: str,
    ) -> bool:
        """Restore a file from backup.

        Args:
            user_id: User identifier
            conv_id: Conversation identifier
            backup_path: Path to backup file
            target_path: Path to restore to

        Returns:
            True if restored successfully
        """
        pass
