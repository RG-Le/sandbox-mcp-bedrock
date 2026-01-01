"""Tests for session monitor."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone, timedelta

from src.config import Settings
from src.session.monitor import SessionMonitor
from src.session.state import SessionInfo, SessionState


@pytest.fixture
def settings():
    """Create test settings."""
    return Settings(
        session_timeout_seconds=900,
        session_idle_timeout_seconds=300,
        enable_session_monitor=True,
        monitor_check_interval_seconds=10,
        sync_before_timeout_seconds=60,
    )


@pytest.fixture
def mock_session_manager():
    """Create a mock session manager."""
    manager = MagicMock()
    manager.registry = MagicMock()
    manager.registry.sessions = {}
    manager._sync_session_files = AsyncMock()
    manager.terminate_session = AsyncMock()
    manager.cleanup_inactive_sessions = AsyncMock(return_value=[])
    return manager


@pytest.fixture
def monitor(mock_session_manager, settings):
    """Create a session monitor."""
    return SessionMonitor(mock_session_manager, settings)


def create_session(
    session_id: str = "sess-1",
    user_id: str = "user1",
    conv_id: str = "conv1",
    created_at: datetime | None = None,
    last_activity_at: datetime | None = None,
) -> SessionInfo:
    """Helper to create a session."""
    session = SessionInfo(
        session_id=session_id,
        user_id=user_id,
        conv_id=conv_id,
        code_interpreter_id="interp-1",
    )
    session.state = SessionState.READY
    if created_at:
        session.created_at = created_at
    if last_activity_at:
        session.last_activity_at = last_activity_at
    return session


class TestSessionMonitor:
    """Tests for SessionMonitor."""

    @pytest.mark.asyncio
    async def test_start_and_stop(self, monitor):
        """Test starting and stopping the monitor."""
        print("\n[TEST: START] test_start_and_stop")
        assert not monitor.is_running
        
        print("[TEST: STEP] Starting monitor")
        await monitor.start()
        assert monitor.is_running
        
        print("[TEST: STEP] Stopping monitor")
        await monitor.stop()
        assert not monitor.is_running
        print("[TEST: SUCCESS] Monitor lifecycle validated")

    @pytest.mark.asyncio
    async def test_disabled_monitor(self, mock_session_manager):
        """Test that disabled monitor doesn't start."""
        settings = Settings(enable_session_monitor=False)
        monitor = SessionMonitor(mock_session_manager, settings)
        
        await monitor.start()
        assert not monitor.is_running

    @pytest.mark.asyncio
    async def test_check_session_approaching_timeout(
        self, monitor, mock_session_manager, settings
    ):
        """Test session sync when approaching timeout."""
        print("\n[TEST: START] test_check_session_approaching_timeout")
        now = datetime.now(timezone.utc)
        # Session created almost timeout ago
        created_at = now - timedelta(
            seconds=settings.session_timeout_seconds - 30  # 30s before timeout
        )
        
        session = create_session(created_at=created_at, last_activity_at=now)
        mock_session_manager.registry.sessions = {
            session.session_key: session
        }
        
        print(f"[TEST: STEP] Running check_sessions. Created at: {created_at}")
        await monitor._check_sessions()
        
        # Should have synced due to approaching timeout
        print("[TEST: STEP] Validating sync call")
        mock_session_manager._sync_session_files.assert_called()
        print("[TEST: SUCCESS] Auto-sync triggered for session near timeout")

    @pytest.mark.asyncio
    async def test_check_session_idle(
        self, monitor, mock_session_manager, settings
    ):
        """Test session sync when idle timeout reached."""
        print("\n[TEST: START] test_check_session_idle")
        now = datetime.now(timezone.utc)
        # Session last active beyond idle timeout
        last_activity = now - timedelta(
            seconds=settings.session_idle_timeout_seconds + 60
        )
        
        session = create_session(last_activity_at=last_activity)
        mock_session_manager.registry.sessions = {
            session.session_key: session
        }
        
        print(f"[TEST: STEP] Running check_sessions. Last activity: {last_activity}")
        await monitor._check_sessions()
        
        # Should have synced due to idle timeout
        print("[TEST: STEP] Validating sync call")
        mock_session_manager._sync_session_files.assert_called()
        print("[TEST: SUCCESS] Auto-sync triggered for idle session")

    @pytest.mark.asyncio
    async def test_check_session_active_no_sync(
        self, monitor, mock_session_manager, settings
    ):
        """Test that active session isn't synced unnecessarily."""
        now = datetime.now(timezone.utc)
        # Recently created, recently active
        session = create_session(
            created_at=now - timedelta(seconds=60),
            last_activity_at=now - timedelta(seconds=10),
        )
        mock_session_manager.registry.sessions = {
            session.session_key: session
        }
        
        await monitor._check_sessions()
        
        # Should NOT have synced
        mock_session_manager._sync_session_files.assert_not_called()

    @pytest.mark.asyncio
    async def test_force_sync_all(self, monitor, mock_session_manager):
        """Test force syncing all sessions."""
        session1 = create_session("s1", "u1", "c1")
        session2 = create_session("s2", "u2", "c2")
        mock_session_manager.registry.sessions = {
            session1.session_key: session1,
            session2.session_key: session2,
        }
        
        synced = await monitor.force_sync_all()
        
        assert len(synced) == 2
        assert mock_session_manager._sync_session_files.call_count == 2

    @pytest.mark.asyncio
    async def test_skip_already_syncing(self, monitor, mock_session_manager):
        """Test that already syncing sessions are skipped."""
        session = create_session()
        session.state = SessionState.SYNCING
        mock_session_manager.registry.sessions = {
            session.session_key: session
        }
        
        synced = await monitor.force_sync_all()
        
        assert len(synced) == 0
        mock_session_manager._sync_session_files.assert_not_called()

    @pytest.mark.asyncio
    async def test_skip_inactive_sessions(self, monitor, mock_session_manager):
        """Test that inactive sessions are skipped."""
        session = create_session()
        session.state = SessionState.TERMINATED
        mock_session_manager.registry.sessions = {
            session.session_key: session
        }
        
        await monitor._check_sessions()
        
        mock_session_manager._sync_session_files.assert_not_called()

    @pytest.mark.asyncio
    async def test_callback_on_sync(self, mock_session_manager, settings):
        """Test that callbacks are called on sync."""
        on_synced = AsyncMock()
        monitor = SessionMonitor(
            mock_session_manager, 
            settings,
            on_session_synced=on_synced,
        )
        
        session = create_session()
        
        await monitor._sync_session(session, "test")
        
        on_synced.assert_called_once_with(session)

    @pytest.mark.asyncio
    async def test_callback_on_warning(self, mock_session_manager, settings):
        """Test that warning callbacks are called for idle sessions."""
        on_warning = AsyncMock()
        monitor = SessionMonitor(
            mock_session_manager,
            settings,
            on_session_warning=on_warning,
        )
        
        now = datetime.now(timezone.utc)
        last_activity = now - timedelta(
            seconds=settings.session_idle_timeout_seconds + 60
        )
        
        session = create_session(last_activity_at=last_activity)
        mock_session_manager.registry.sessions = {
            session.session_key: session
        }
        
        await monitor._check_sessions()
        
        on_warning.assert_called_once()

    @pytest.mark.asyncio
    async def test_sync_error_handling(self, mock_session_manager, settings):
        """Test error handling during sync."""
        print("\n[TEST: START] test_sync_error_handling")
        print("[TEST: STEP] Mocking sync failure")
        mock_session_manager._sync_session_files.side_effect = Exception("Sync failed")
        
        monitor = SessionMonitor(mock_session_manager, settings)
        session = create_session()
        
        print("[TEST: STEP] Calling _sync_session")
        await monitor._sync_session(session, "test")
        
        print(f"[TEST: STEP] Session state: {session.state}")
        assert session.state == SessionState.ERROR
        assert "sync_error" in session.metadata
        print("[TEST: SUCCESS] Error handling and metadata update validated")
