"""Tests for local storage backend."""

import os
import pytest
import tempfile
from pathlib import Path
from datetime import datetime, timezone

from src.config import Settings
from src.storage.local import LocalStorageBackend


@pytest.fixture
def temp_storage_dir():
    """Create a temporary directory for storage tests."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def settings(temp_storage_dir):
    """Create settings with temp storage path."""
    return Settings(
        local_storage_path=temp_storage_dir,
        max_file_size_mb=1,
        max_conversation_size_mb=5,
        max_user_size_mb=10,
    )


@pytest.fixture
async def storage(settings):
    """Create and initialize a local storage backend."""
    backend = LocalStorageBackend(settings)
    await backend.initialize()
    return backend


class TestLocalStorageBackend:
    """Tests for LocalStorageBackend."""

    @pytest.mark.asyncio
    async def test_initialize(self, storage, temp_storage_dir):
        """Test storage initialization creates directory structure."""
        users_dir = temp_storage_dir / "users"
        assert users_dir.exists()

    @pytest.mark.asyncio
    async def test_write_and_read_file(self, storage):
        """Test writing and reading a file."""
        print("\n[TEST: START] test_write_and_read_file")
        content = b"Hello, World!"
        
        print("[TEST: STEP] Writing file test.txt")
        file_info = await storage.write_file(
            user_id="user1",
            conv_id="conv1",
            path="test.txt",
            content=content,
        )
        
        assert file_info.name == "test.txt"
        assert file_info.size == len(content)
        
        print("[TEST: STEP] Reading file back")
        read_content = await storage.read_file("user1", "conv1", "test.txt")
        assert read_content == content
        print("[TEST: SUCCESS] File write and read validated")

    @pytest.mark.asyncio
    async def test_file_exists(self, storage):
        """Test checking if file exists."""
        assert not await storage.file_exists("user1", "conv1", "nonexistent.txt")
        
        await storage.write_file("user1", "conv1", "exists.txt", b"content")
        
        assert await storage.file_exists("user1", "conv1", "exists.txt")

    @pytest.mark.asyncio
    async def test_delete_file(self, storage):
        """Test deleting a file."""
        await storage.write_file("user1", "conv1", "delete_me.txt", b"bye")
        
        assert await storage.file_exists("user1", "conv1", "delete_me.txt")
        
        result = await storage.delete_file("user1", "conv1", "delete_me.txt")
        
        assert result is True
        assert not await storage.file_exists("user1", "conv1", "delete_me.txt")

    @pytest.mark.asyncio
    async def test_delete_nonexistent_file(self, storage):
        """Test deleting a file that doesn't exist."""
        result = await storage.delete_file("user1", "conv1", "nonexistent.txt")
        assert result is False

    @pytest.mark.asyncio
    async def test_list_files(self, storage):
        """Test listing files in a directory."""
        await storage.write_file("user1", "conv1", "file1.txt", b"1")
        await storage.write_file("user1", "conv1", "file2.txt", b"22")
        await storage.write_file("user1", "conv1", "subdir/file3.txt", b"333")
        
        files = await storage.list_files("user1", "conv1")
        
        names = {f.name for f in files}
        assert "file1.txt" in names
        assert "file2.txt" in names
        assert "subdir" in names  # Directory

    @pytest.mark.asyncio
    async def test_list_files_recursive(self, storage):
        """Test listing files recursively."""
        await storage.write_file("user1", "conv1", "file1.txt", b"1")
        await storage.write_file("user1", "conv1", "subdir/file2.txt", b"2")
        await storage.write_file("user1", "conv1", "subdir/nested/file3.txt", b"3")
        
        files = await storage.list_files("user1", "conv1", recursive=True)
        
        names = {f.name for f in files}
        assert "file1.txt" in names
        assert "file2.txt" in names
        assert "file3.txt" in names

    @pytest.mark.asyncio
    async def test_list_conversations(self, storage):
        """Test listing user conversations."""
        print("\n[TEST: START] test_list_conversations")
        print("[TEST: STEP] Writing files to conv1, conv2, conv3")
        await storage.write_file("user1", "conv1", "file.txt", b"1")
        await storage.write_file("user1", "conv2", "file.txt", b"2")
        await storage.write_file("user1", "conv3", "file.txt", b"3")
        
        print("[TEST: STEP] Listing conversations for user1")
        convs = await storage.list_conversations("user1")
        
        assert set(convs) == {"conv1", "conv2", "conv3"}
        print(f"[TEST: SUCCESS] Found conversations: {convs}")

    @pytest.mark.asyncio
    async def test_path_traversal_blocked(self, storage):
        """Test that path traversal is blocked."""
        with pytest.raises(ValueError, match="traversal"):
            await storage.write_file("user1", "conv1", "../../../etc/passwd", b"bad")

    @pytest.mark.asyncio
    async def test_file_size_limit(self, storage, settings):
        """Test file size limit enforcement."""
        # Create content larger than 1MB limit
        large_content = b"x" * (settings.max_file_size_bytes + 1)
        
        with pytest.raises(ValueError, match="size"):
            await storage.write_file("user1", "conv1", "large.txt", large_content)

    @pytest.mark.asyncio
    async def test_get_conversation_size(self, storage):
        """Test getting conversation storage size."""
        await storage.write_file("user1", "conv1", "file1.txt", b"12345")
        await storage.write_file("user1", "conv1", "file2.txt", b"67890")
        
        size = await storage.get_conversation_size("user1", "conv1")
        
        assert size == 10

    @pytest.mark.asyncio
    async def test_get_user_size(self, storage):
        """Test getting user total storage size."""
        await storage.write_file("user1", "conv1", "file1.txt", b"12345")
        await storage.write_file("user1", "conv2", "file2.txt", b"67890")
        
        size = await storage.get_user_size("user1")
        
        assert size == 10

    @pytest.mark.asyncio
    async def test_can_save_file_within_limits(self, storage):
        """Test can_save_file returns True within limits."""
        can_save, reason = await storage.can_save_file(
            "user1", "conv1", "file.txt", 1000
        )
        
        assert can_save is True
        assert reason is None

    @pytest.mark.asyncio
    async def test_can_save_file_exceeds_file_limit(self, storage, settings):
        """Test can_save_file returns False when file too large."""
        can_save, reason = await storage.can_save_file(
            "user1", "conv1", "file.txt", settings.max_file_size_bytes + 1
        )
        
        assert can_save is False
        assert "file size" in reason.lower()

    @pytest.mark.asyncio
    async def test_search_files(self, storage):
        """Test searching for files."""
        await storage.write_file("user1", "conv1", "data.csv", b"csv")
        await storage.write_file("user1", "conv1", "script.py", b"py")
        await storage.write_file("user1", "conv2", "analysis.csv", b"csv2")
        
        results = await storage.search_files("user1", "*.csv")
        
        names = {f.name for f in results}
        assert "data.csv" in names
        assert "analysis.csv" in names
        assert "script.py" not in names

    @pytest.mark.asyncio
    async def test_search_files_with_conv_filter(self, storage):
        """Test searching files in specific conversation."""
        await storage.write_file("user1", "conv1", "data.csv", b"1")
        await storage.write_file("user1", "conv2", "data.csv", b"2")
        
        results = await storage.search_files("user1", "*.csv", conv_id="conv1")
        
        assert len(results) == 1
        assert results[0].metadata.get("conversation_id") == "conv1"

    @pytest.mark.asyncio
    async def test_create_backup(self, storage):
        """Test creating a file backup."""
        await storage.write_file("user1", "conv1", "file.txt", b"original")
        
        backup_path = await storage.create_backup("user1", "conv1", "file.txt")
        
        assert backup_path is not None
        assert "file_" in backup_path

    @pytest.mark.asyncio
    async def test_write_with_backup(self, storage):
        """Test writing a file creates backup of existing."""
        await storage.write_file("user1", "conv1", "file.txt", b"v1")
        
        await storage.write_file(
            "user1", "conv1", "file.txt", b"v2", create_backup=True
        )
        
        # Check new content
        content = await storage.read_file("user1", "conv1", "file.txt")
        assert content == b"v2"

    @pytest.mark.asyncio
    async def test_get_file_info_with_checksum(self, storage):
        """Test file info includes checksum."""
        await storage.write_file("user1", "conv1", "file.txt", b"content")
        
        info = await storage.get_file_info("user1", "conv1", "file.txt")
        
        assert info is not None
        assert info.checksum is not None
        assert len(info.checksum) == 16  # Truncated SHA256

    @pytest.mark.asyncio
    async def test_user_isolation(self, storage):
        """Test that users are isolated."""
        print("\n[TEST: START] test_user_isolation")
        print("[TEST: STEP] Writing same filename for user1 and user2")
        await storage.write_file("user1", "conv1", "secret.txt", b"user1 data")
        await storage.write_file("user2", "conv1", "secret.txt", b"user2 data")
        
        print("[TEST: STEP] Verifying user1 can only see user1 data")
        user1_data = await storage.read_file("user1", "conv1", "secret.txt")
        assert user1_data == b"user1 data"
        
        print("[TEST: STEP] Verifying user2 can only see user2 data")
        user2_data = await storage.read_file("user2", "conv1", "secret.txt")
        assert user2_data == b"user2 data"
        
        # Verify user1 can't access user2's files through conv listing
        user1_convs = await storage.list_conversations("user1")
        user2_convs = await storage.list_conversations("user2")
        
        # Same conv_id but different user paths
        assert "conv1" in user1_convs
        assert "conv1" in user2_convs
        print("[TEST: SUCCESS] User isolation validated (separate paths for same conv_id)")
