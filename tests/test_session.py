"""Tests for session management."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone

from src.config import Settings, AccessMode
from src.session.manager import SessionManager
from src.session.state import SessionInfo, SessionState, SessionRegistry


@pytest.fixture
def mock_interpreter():
    """Create a mock code interpreter client."""
    interpreter = MagicMock()
    interpreter.interpreter_id = "test-interpreter-123"
    interpreter.start_session = AsyncMock(return_value={
        "sessionId": "session-abc-123",
    })
    interpreter.stop_session = AsyncMock(return_value={})
    interpreter.list_files = AsyncMock(return_value=[])
    interpreter.upload_file = AsyncMock(return_value={})
    interpreter.download_file = AsyncMock(return_value=b"file content")
    return interpreter


@pytest.fixture
def mock_storage():
    """Create a mock storage backend."""
    storage = MagicMock()
    storage.list_files = AsyncMock(return_value=[])
    storage.list_conversations = AsyncMock(return_value=["conv1", "conv2"])
    storage.read_file = AsyncMock(return_value=b"content")
    storage.write_file = AsyncMock()
    storage.can_save_file = AsyncMock(return_value=(True, None))
    return storage


@pytest.fixture
def settings():
    """Create test settings."""
    return Settings(
        session_timeout_seconds=900,
        max_file_size_mb=10,
        max_conversation_size_mb=50,
        max_user_size_mb=100,
    )


@pytest.fixture
def session_manager(mock_interpreter, mock_storage, settings):
    """Create a session manager with mocks."""
    return SessionManager(mock_interpreter, mock_storage, settings)


class TestSessionRegistry:
    """Tests for SessionRegistry."""

    def test_register_and_get(self):
        """Test registering and retrieving a session."""
        registry = SessionRegistry()
        session = SessionInfo(
            session_id="sess-1",
            user_id="user1",
            conv_id="conv1",
            code_interpreter_id="interp-1",
        )
        
        registry.register(session)
        retrieved = registry.get("user1", "conv1")
        
        assert retrieved == session

    def test_get_nonexistent(self):
        """Test getting a nonexistent session."""
        registry = SessionRegistry()
        result = registry.get("user1", "conv1")
        assert result is None

    def test_get_by_session_id(self):
        """Test getting session by AWS session ID."""
        registry = SessionRegistry()
        session = SessionInfo(
            session_id="aws-session-123",
            user_id="user1",
            conv_id="conv1",
            code_interpreter_id="interp-1",
        )
        registry.register(session)
        
        retrieved = registry.get_by_session_id("aws-session-123")
        
        assert retrieved == session

    def test_get_user_sessions(self):
        """Test getting all sessions for a user."""
        registry = SessionRegistry()
        
        for i in range(3):
            session = SessionInfo(
                session_id=f"sess-{i}",
                user_id="user1",
                conv_id=f"conv{i}",
                code_interpreter_id="interp-1",
            )
            registry.register(session)
        
        # Add one for different user
        other_session = SessionInfo(
            session_id="other-sess",
            user_id="user2",
            conv_id="conv1",
            code_interpreter_id="interp-1",
        )
        registry.register(other_session)
        
        user1_sessions = registry.get_user_sessions("user1")
        
        assert len(user1_sessions) == 3
        assert all(s.user_id == "user1" for s in user1_sessions)

    def test_remove(self):
        """Test removing a session."""
        registry = SessionRegistry()
        session = SessionInfo(
            session_id="sess-1",
            user_id="user1",
            conv_id="conv1",
            code_interpreter_id="interp-1",
        )
        registry.register(session)
        
        removed = registry.remove("user1", "conv1")
        
        assert removed == session
        assert registry.get("user1", "conv1") is None


class TestSessionInfo:
    """Tests for SessionInfo."""

    def test_session_key(self):
        """Test session key generation."""
        session = SessionInfo(
            session_id="sess-1",
            user_id="alice",
            conv_id="chat-001",
            code_interpreter_id="interp-1",
        )
        
        assert session.session_key == "alice:chat-001"

    def test_is_active(self):
        """Test is_active property."""
        session = SessionInfo(
            session_id="sess-1",
            user_id="user1",
            conv_id="conv1",
            code_interpreter_id="interp-1",
        )
        
        session.state = SessionState.READY
        assert session.is_active
        
        session.state = SessionState.EXECUTING
        assert session.is_active
        
        session.state = SessionState.TERMINATED
        assert not session.is_active
        
        session.state = SessionState.ERROR
        assert not session.is_active

    def test_track_files(self):
        """Test file tracking."""
        session = SessionInfo(
            session_id="sess-1",
            user_id="user1",
            conv_id="conv1",
            code_interpreter_id="interp-1",
        )
        
        session.add_uploaded_file("data.csv")
        session.add_uploaded_file("data.csv")  # Duplicate
        session.add_created_file("output.txt")
        
        assert session.files_uploaded == ["data.csv"]
        assert session.files_created == ["output.txt"]

    def test_increment_execution(self):
        """Test execution counter."""
        session = SessionInfo(
            session_id="sess-1",
            user_id="user1",
            conv_id="conv1",
            code_interpreter_id="interp-1",
        )
        
        assert session.execution_count == 0
        
        session.increment_execution()
        session.increment_execution()
        
        assert session.execution_count == 2


class TestSessionManager:
    """Tests for SessionManager."""

    @pytest.mark.asyncio
    async def test_create_session(self, session_manager, mock_interpreter):
        """Test creating a new session."""
        print("\n[TEST: START] test_create_session")
        print("[TEST: STEP] Calling create_session with LOCAL mode")
        session = await session_manager.create_session(
            user_id="user1",
            conv_id="conv1",
            access_mode=AccessMode.LOCAL,
        )
        
        print(f"[TEST: STEP] Session created: {session.session_id}")
        assert session.user_id == "user1"
        assert session.conv_id == "conv1"
        assert session.session_id == "session-abc-123"
        assert session.access_mode == AccessMode.LOCAL
        assert session.state == SessionState.READY
        
        mock_interpreter.start_session.assert_called_once()
        print("[TEST: SUCCESS] Session properties and AWS call validated")

    @pytest.mark.asyncio
    async def test_create_session_duplicate(self, session_manager):
        """Test creating duplicate session raises error."""
        await session_manager.create_session("user1", "conv1")
        
        with pytest.raises(ValueError, match="already exists"):
            await session_manager.create_session("user1", "conv1")

    @pytest.mark.asyncio
    async def test_get_session(self, session_manager):
        """Test getting an existing session."""
        created = await session_manager.create_session("user1", "conv1")
        
        retrieved = await session_manager.get_session("user1", "conv1")
        
        assert retrieved == created

    @pytest.mark.asyncio
    async def test_get_session_nonexistent(self, session_manager):
        """Test getting a nonexistent session."""
        result = await session_manager.get_session("user1", "nonexistent")
        assert result is None

    @pytest.mark.asyncio
    async def test_switch_mode(self, session_manager, mock_interpreter):
        """Test switching access mode."""
        print("\n[TEST: START] test_switch_mode")
        print("[TEST: STEP] Creating initial session in LOCAL mode")
        await session_manager.create_session(
            "user1", "conv1", access_mode=AccessMode.LOCAL
        )
        
        print("[TEST: STEP] Switching to GLOBAL mode")
        session = await session_manager.switch_mode(
            "user1", "conv1", AccessMode.GLOBAL
        )
        
        assert session.access_mode == AccessMode.GLOBAL
        print("[TEST: STEP] Validating manifest upload to AWS interpreter")
        assert mock_interpreter.upload_file.called
        print("[TEST: SUCCESS] Mode switch and manifest upload validated")

    @pytest.mark.asyncio
    async def test_switch_mode_no_session(self, session_manager):
        """Test switching mode without session raises error."""
        with pytest.raises(ValueError, match="No active session"):
            await session_manager.switch_mode("user1", "conv1", AccessMode.GLOBAL)

    @pytest.mark.asyncio
    async def test_terminate_session(self, session_manager, mock_interpreter):
        """Test terminating a session."""
        print("\n[TEST: START] test_terminate_session")
        print("[TEST: STEP] Creating session to terminate")
        await session_manager.create_session("user1", "conv1")
        
        print("[TEST: STEP] Calling terminate_session with sync_files=True")
        session = await session_manager.terminate_session(
            "user1", "conv1", sync_files=True
        )
        
        assert session.state == SessionState.TERMINATED
        print("[TEST: STEP] Validating AWS stop_session call")
        mock_interpreter.stop_session.assert_called_once()
        
        # Session should be removed from registry
        assert await session_manager.get_session("user1", "conv1") is None
        print("[TEST: SUCCESS] Session termination and registry cleanup validated")

    @pytest.mark.asyncio
    async def test_terminate_session_without_sync(self, session_manager, mock_interpreter):
        """Test terminating without file sync."""
        await session_manager.create_session("user1", "conv1")
        
        mock_interpreter.list_files.reset_mock()
        
        await session_manager.terminate_session(
            "user1", "conv1", sync_files=False
        )
        
        # list_files should not be called when sync_files=False
        # (it's only called during sync)

    @pytest.mark.asyncio
    async def test_get_or_create_session_new(self, session_manager):
        """Test get_or_create creates new session."""
        session = await session_manager.get_or_create_session("user1", "conv1")
        
        assert session.user_id == "user1"
        assert session.state == SessionState.READY

    @pytest.mark.asyncio
    async def test_get_or_create_session_existing(self, session_manager):
        """Test get_or_create returns existing session."""
        created = await session_manager.create_session("user1", "conv1")
        
        retrieved = await session_manager.get_or_create_session("user1", "conv1")
        
        assert retrieved == created

    @pytest.mark.asyncio
    async def test_list_user_sessions(self, session_manager):
        """Test listing user sessions."""
        await session_manager.create_session("user1", "conv1")
        await session_manager.create_session("user1", "conv2")
        await session_manager.create_session("user2", "conv1")
        
        user1_sessions = session_manager.list_user_sessions("user1")
        
        assert len(user1_sessions) == 2
        assert all(s.user_id == "user1" for s in user1_sessions)

    @pytest.mark.asyncio
    async def test_cleanup_inactive_sessions(self, session_manager):
        """Test cleaning up inactive sessions."""
        session = await session_manager.create_session("user1", "conv1")
        session.state = SessionState.ERROR  # Make it inactive
        
        cleaned = await session_manager.cleanup_inactive_sessions()
        
        assert len(cleaned) == 1
        assert cleaned[0] == session

    @pytest.mark.asyncio
    async def test_session_with_initial_files_local(
        self, session_manager, mock_storage, mock_interpreter
    ):
        """Test session uploads files in local mode."""
        # Mock some existing files
        from src.storage.base import FileInfo
        mock_storage.list_files.return_value = [
            FileInfo(name="data.csv", path="data.csv", size=100),
        ]
        
        session = await session_manager.create_session(
            "user1", "conv1", access_mode=AccessMode.LOCAL
        )
        
        # Should have uploaded the file
        assert mock_interpreter.upload_file.called
        assert "data.csv" in session.files_uploaded

    @pytest.mark.asyncio
    async def test_session_with_manifest_global(
        self, session_manager, mock_storage, mock_interpreter
    ):
        """Test session creates manifest in global mode."""
        session = await session_manager.create_session(
            "user1", "conv1", access_mode=AccessMode.GLOBAL
        )
        
        # Should have uploaded manifest
        calls = mock_interpreter.upload_file.call_args_list
        filenames = [call.args[1] for call in calls]
        assert "__workspace_manifest__.json" in filenames
