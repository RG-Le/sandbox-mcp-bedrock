"""S3 storage backend for production use."""

import hashlib
import io
from datetime import datetime, timezone
from fnmatch import fnmatch
from typing import Any

import boto3
import structlog
from botocore.exceptions import ClientError

from ..config import Settings, get_settings
from .base import FileInfo, StorageBackend

logger = structlog.get_logger()


class S3StorageBackend(StorageBackend):
    """Storage backend using Amazon S3."""

    def __init__(self, settings: Settings | None = None) -> None:
        """Initialize S3 storage backend.

        Args:
            settings: Application settings
        """
        self.settings = settings or get_settings()
        self._bucket = self.settings.s3_bucket_name
        self._prefix = self.settings.s3_prefix
        self._log = logger.bind(component="s3_storage", bucket=self._bucket)

        self._client: Any = None

    @property
    def client(self) -> Any:
        """Get S3 client, creating if needed."""
        if self._client is None:
            self._client = boto3.client(
                "s3",
                region_name=self.settings.aws_region,
                aws_access_key_id=self.settings.aws_access_key_id or None,
                aws_secret_access_key=self.settings.aws_secret_access_key or None,
            )
        return self._client

    async def initialize(self) -> None:
        """Verify S3 bucket access."""
        log = self._log
        log.info("Initializing S3 storage")

        try:
            self.client.head_bucket(Bucket=self._bucket)
            log.info("S3 bucket accessible")
        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "")
            if error_code == "404":
                raise RuntimeError(f"S3 bucket not found: {self._bucket}")
            elif error_code == "403":
                raise RuntimeError(f"Access denied to S3 bucket: {self._bucket}")
            raise

    def _get_key(self, user_id: str, conv_id: str, path: str = "") -> str:
        """Get S3 key for a path."""
        # Sanitize components
        safe_user = self._sanitize_component(user_id)
        safe_conv = self._sanitize_component(conv_id)
        safe_path = path.lstrip("/")

        parts = [self._prefix, safe_user, safe_conv, "workspace"]
        if safe_path:
            parts.append(safe_path)

        return "/".join(parts)

    def _get_user_prefix(self, user_id: str) -> str:
        """Get S3 prefix for a user."""
        safe_user = self._sanitize_component(user_id)
        return f"{self._prefix}/{safe_user}/"

    def _get_backup_key(self, user_id: str, conv_id: str, path: str) -> str:
        """Get S3 key for a backup."""
        safe_user = self._sanitize_component(user_id)
        safe_conv = self._sanitize_component(conv_id)
        return f"{self._prefix}/{safe_user}/{safe_conv}/.backups/{path}"

    def _sanitize_component(self, component: str) -> str:
        """Sanitize a path component."""
        return component.replace("/", "_").replace("\\", "_").strip(". ")

    def _parse_s3_object(self, obj: dict, prefix: str) -> FileInfo:
        """Parse S3 object into FileInfo."""
        key = obj["Key"]
        relative_path = key[len(prefix):].lstrip("/")
        name = relative_path.split("/")[-1]

        return FileInfo(
            name=name,
            path=relative_path,
            size=obj.get("Size", 0),
            is_directory=key.endswith("/"),
            modified_at=obj.get("LastModified"),
            checksum=obj.get("ETag", "").strip('"')[:16],
        )

    # ========== File Operations ==========

    async def read_file(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bytes:
        """Read a file from S3."""
        key = self._get_key(user_id, conv_id, path)

        try:
            response = self.client.get_object(Bucket=self._bucket, Key=key)
            return response["Body"].read()
        except ClientError as e:
            if e.response["Error"]["Code"] == "NoSuchKey":
                raise FileNotFoundError(f"File not found: {path}")
            raise

    async def write_file(
        self,
        user_id: str,
        conv_id: str,
        path: str,
        content: bytes,
        create_backup: bool = False,
    ) -> FileInfo:
        """Write a file to S3."""
        log = self._log.bind(user_id=user_id, conv_id=conv_id, path=path)

        # Check file size limit
        if len(content) > self.settings.max_file_size_bytes:
            raise ValueError(
                f"File size ({len(content)} bytes) exceeds limit "
                f"({self.settings.max_file_size_bytes} bytes)"
            )

        # Check storage limits
        can_save, reason = await self.can_save_file(user_id, conv_id, path, len(content))
        if not can_save:
            raise ValueError(f"Cannot save file: {reason}")

        key = self._get_key(user_id, conv_id, path)

        # Create backup if requested
        if create_backup and await self.file_exists(user_id, conv_id, path):
            await self.create_backup(user_id, conv_id, path)

        # Upload file
        self.client.put_object(
            Bucket=self._bucket,
            Key=key,
            Body=content,
        )

        log.debug("File written to S3", size=len(content))

        # Return file info
        return FileInfo(
            name=path.split("/")[-1],
            path=path,
            size=len(content),
            is_directory=False,
            modified_at=datetime.now(timezone.utc),
            checksum=hashlib.sha256(content).hexdigest()[:16],
        )

    async def delete_file(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bool:
        """Delete a file from S3."""
        key = self._get_key(user_id, conv_id, path)

        try:
            # Check if exists first
            self.client.head_object(Bucket=self._bucket, Key=key)
            self.client.delete_object(Bucket=self._bucket, Key=key)
            return True
        except ClientError:
            return False

    async def file_exists(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bool:
        """Check if a file exists in S3."""
        key = self._get_key(user_id, conv_id, path)

        try:
            self.client.head_object(Bucket=self._bucket, Key=key)
            return True
        except ClientError:
            return False

    async def get_file_info(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> FileInfo | None:
        """Get information about a file."""
        key = self._get_key(user_id, conv_id, path)

        try:
            response = self.client.head_object(Bucket=self._bucket, Key=key)
            return FileInfo(
                name=path.split("/")[-1],
                path=path,
                size=response.get("ContentLength", 0),
                is_directory=False,
                modified_at=response.get("LastModified"),
                checksum=response.get("ETag", "").strip('"')[:16],
            )
        except ClientError:
            return None

    # ========== Directory Operations ==========

    async def list_files(
        self,
        user_id: str,
        conv_id: str,
        path: str = "",
        recursive: bool = False,
    ) -> list[FileInfo]:
        """List files in S3."""
        prefix = self._get_key(user_id, conv_id, path)
        if not prefix.endswith("/"):
            prefix += "/"

        files = []
        paginator = self.client.get_paginator("list_objects_v2")

        params = {"Bucket": self._bucket, "Prefix": prefix}
        if not recursive:
            params["Delimiter"] = "/"

        for page in paginator.paginate(**params):
            # Handle files
            for obj in page.get("Contents", []):
                if obj["Key"] != prefix:  # Skip the directory itself
                    files.append(self._parse_s3_object(obj, prefix))

            # Handle "directories" (common prefixes)
            if not recursive:
                for prefix_obj in page.get("CommonPrefixes", []):
                    dir_path = prefix_obj["Prefix"][len(prefix):].rstrip("/")
                    files.append(
                        FileInfo(
                            name=dir_path,
                            path=dir_path,
                            size=0,
                            is_directory=True,
                        )
                    )

        return files

    async def list_conversations(self, user_id: str) -> list[str]:
        """List all conversations for a user."""
        prefix = self._get_user_prefix(user_id)

        conversations = set()
        paginator = self.client.get_paginator("list_objects_v2")

        for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix, Delimiter="/"):
            for prefix_obj in page.get("CommonPrefixes", []):
                conv_id = prefix_obj["Prefix"][len(prefix):].rstrip("/")
                if not conv_id.startswith("."):
                    conversations.add(conv_id)

        return list(conversations)

    async def create_directory(
        self,
        user_id: str,
        conv_id: str,
        path: str,
    ) -> bool:
        """Create a directory marker in S3."""
        key = self._get_key(user_id, conv_id, path)
        if not key.endswith("/"):
            key += "/"

        self.client.put_object(Bucket=self._bucket, Key=key, Body=b"")
        return True

    # ========== Storage Limits ==========

    async def get_conversation_size(
        self,
        user_id: str,
        conv_id: str,
    ) -> int:
        """Get total size of a conversation's storage."""
        prefix = self._get_key(user_id, conv_id)
        total_size = 0

        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                # Skip backup files
                if "/.backups/" not in obj["Key"]:
                    total_size += obj.get("Size", 0)

        return total_size

    async def get_user_size(self, user_id: str) -> int:
        """Get total size of a user's storage."""
        prefix = self._get_user_prefix(user_id)
        total_size = 0

        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                # Skip backup files
                if "/.backups/" not in obj["Key"]:
                    total_size += obj.get("Size", 0)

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
                f"File size ({size} bytes) exceeds limit ({self.settings.max_file_size_bytes})",
            )

        # Get existing file size if updating
        existing_size = 0
        info = await self.get_file_info(user_id, conv_id, filename)
        if info:
            existing_size = info.size

        # Check conversation limit
        conv_size = await self.get_conversation_size(user_id, conv_id)
        if conv_size - existing_size + size > self.settings.max_conversation_size_bytes:
            return (False, "Conversation storage limit exceeded")

        # Check user limit
        user_size = await self.get_user_size(user_id)
        if user_size - existing_size + size > self.settings.max_user_size_bytes:
            return (False, "User storage limit exceeded")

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

        if conv_id:
            conversations = [conv_id]
        else:
            conversations = await self.list_conversations(user_id)

        for cid in conversations:
            files = await self.list_files(user_id, cid, recursive=True)

            for file_info in files:
                if file_info.is_directory:
                    continue

                if not fnmatch(file_info.name.lower(), query.lower()):
                    continue

                if file_types:
                    ext = file_info.extension.lstrip(".")
                    if ext not in file_types:
                        continue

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
        source_key = self._get_key(user_id, conv_id, path)

        try:
            self.client.head_object(Bucket=self._bucket, Key=source_key)
        except ClientError:
            return None

        # Create backup key with timestamp
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = path.split("/")[-1]
        name_parts = filename.rsplit(".", 1)
        if len(name_parts) == 2:
            backup_name = f"{name_parts[0]}_{timestamp}.{name_parts[1]}"
        else:
            backup_name = f"{filename}_{timestamp}"

        backup_key = self._get_backup_key(user_id, conv_id, backup_name)

        # Copy to backup location
        self.client.copy_object(
            Bucket=self._bucket,
            Key=backup_key,
            CopySource={"Bucket": self._bucket, "Key": source_key},
        )

        return backup_name

    async def restore_backup(
        self,
        user_id: str,
        conv_id: str,
        backup_path: str,
        target_path: str,
    ) -> bool:
        """Restore a file from backup."""
        backup_key = self._get_backup_key(user_id, conv_id, backup_path)
        target_key = self._get_key(user_id, conv_id, target_path)

        try:
            self.client.copy_object(
                Bucket=self._bucket,
                Key=target_key,
                CopySource={"Bucket": self._bucket, "Key": backup_key},
            )
            return True
        except ClientError:
            return False
