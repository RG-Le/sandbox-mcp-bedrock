"""Background session monitor for automatic sync and cleanup.

This module provides an async background task that monitors session states
and ensures files are synced before AWS session timeout.
"""

import asyncio
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Awaitable

import structlog

from ..config import Settings, get_settings
from .state import SessionInfo, SessionState

if TYPE_CHECKING:
    from .manager import SessionManager

logger = structlog.get_logger()


class SessionMonitor:
    """Background monitor for session health and auto-sync.
    
    This monitor runs as an async background task and:
    1. Checks session idle timeouts
    2. Syncs files before AWS session timeout
    3. Cleans up stale sessions
    4. Emits events for session lifecycle changes
    """

    def __init__(
        self,
        session_manager: "SessionManager",
        settings: Settings | None = None,
        on_session_warning: Callable[[SessionInfo, str], Awaitable[None]] | None = None,
        on_session_synced: Callable[[SessionInfo], Awaitable[None]] | None = None,
    ) -> None:
        """Initialize the session monitor.
        
        Args:
            session_manager: The session manager to monitor
            settings: Application settings
            on_session_warning: Callback for session warnings (idle, expiring)
            on_session_synced: Callback when session is auto-synced
        """
        self.session_manager = session_manager
        self.settings = settings or get_settings()
        self._log = logger.bind(component="session_monitor")
        
        # Callbacks for external notification
        self.on_session_warning = on_session_warning
        self.on_session_synced = on_session_synced
        
        # Task management
        self._task: asyncio.Task | None = None
        self._running = False
        self._stop_event = asyncio.Event()

    async def start(self) -> None:
        """Start the background monitor task."""
        if self._running:
            self._log.warning("Monitor already running")
            return
            
        if not self.settings.enable_session_monitor:
            self._log.info("Session monitor disabled by configuration")
            return
        
        self._log.info(
            "Starting session monitor",
            check_interval=self.settings.monitor_check_interval_seconds,
            sync_before_timeout=self.settings.sync_before_timeout_seconds,
        )
        
        self._running = True
        self._stop_event.clear()
        self._task = asyncio.create_task(self._monitor_loop())

    async def stop(self) -> None:
        """Stop the background monitor task."""
        if not self._running:
            return
            
        self._log.info("Stopping session monitor")
        self._running = False
        self._stop_event.set()
        
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except asyncio.TimeoutError:
                self._task.cancel()
                try:
                    await self._task
                except asyncio.CancelledError:
                    pass
            self._task = None

    async def _monitor_loop(self) -> None:
        """Main monitoring loop."""
        while self._running:
            try:
                await self._check_sessions()
            except Exception as e:
                self._log.error("Error in monitor loop", error=str(e))
            
            # Wait for next check interval or stop signal
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self.settings.monitor_check_interval_seconds,
                )
                # If we get here, stop was requested
                break
            except asyncio.TimeoutError:
                # Normal timeout, continue loop
                continue

    async def _check_sessions(self) -> None:
        """Check all active sessions for timeout/sync needs."""
        now = datetime.now(timezone.utc)
        
        # Get all sessions from registry
        all_sessions = list(self.session_manager.registry.sessions.values())
        
        for session in all_sessions:
            if not session.is_active:
                continue
                
            try:
                await self._check_session(session, now)
            except Exception as e:
                self._log.error(
                    "Error checking session",
                    session_id=session.session_id,
                    error=str(e),
                )

    async def _check_session(self, session: SessionInfo, now: datetime) -> None:
        """Check a single session for timeout/sync needs."""
        log = self._log.bind(session_id=session.session_id)
        
        # Calculate time since last activity
        idle_seconds = (now - session.last_activity_at).total_seconds()
        
        # Calculate time since session creation (for AWS timeout)
        session_age_seconds = (now - session.created_at).total_seconds()
        time_until_timeout = self.settings.session_timeout_seconds - session_age_seconds
        
        log.debug(
            "Checking session",
            idle_seconds=idle_seconds,
            time_until_timeout=time_until_timeout,
        )
        
        # Check if we need to sync before AWS timeout
        if time_until_timeout <= self.settings.sync_before_timeout_seconds:
            if session.state != SessionState.SYNCING:
                log.info("Session approaching timeout, initiating sync")
                await self._sync_session(session, "timeout_approaching")
                return
        
        # Check for idle timeout warning
        if idle_seconds >= self.settings.session_idle_timeout_seconds:
            log.info("Session idle timeout reached")
            await self._handle_idle_session(session, idle_seconds)

    async def _sync_session(self, session: SessionInfo, reason: str) -> None:
        """Sync a session's files to storage.
        
        Args:
            session: Session to sync
            reason: Reason for sync (for logging)
        """
        log = self._log.bind(
            session_id=session.session_id,
            reason=reason,
        )
        
        try:
            # Mark as syncing to prevent duplicate syncs
            old_state = session.state
            session.state = SessionState.SYNCING
            
            # Perform sync
            await self.session_manager._sync_session_files(session)
            
            log.info("Session synced successfully")
            
            # Restore state (unless it was already syncing)
            if old_state != SessionState.SYNCING:
                session.state = SessionState.READY
            
            # Notify callback
            if self.on_session_synced:
                try:
                    await self.on_session_synced(session)
                except Exception as e:
                    log.warning("Sync callback failed", error=str(e))
                    
        except Exception as e:
            log.error("Failed to sync session", error=str(e))
            session.state = SessionState.ERROR
            session.metadata["sync_error"] = str(e)

    async def _handle_idle_session(self, session: SessionInfo, idle_seconds: float) -> None:
        """Handle an idle session.
        
        Args:
            session: The idle session
            idle_seconds: How long the session has been idle
        """
        log = self._log.bind(session_id=session.session_id)
        
        # First, ensure files are synced
        if session.state != SessionState.SYNCING:
            log.info("Syncing idle session")
            await self._sync_session(session, "idle_timeout")
        
        # Notify about idle session
        if self.on_session_warning:
            try:
                warning_msg = (
                    f"Session has been idle for {int(idle_seconds)} seconds. "
                    f"Files have been synced to storage."
                )
                await self.on_session_warning(session, warning_msg)
            except Exception as e:
                log.warning("Warning callback failed", error=str(e))

    async def force_sync_all(self) -> list[SessionInfo]:
        """Force sync all active sessions.
        
        Returns:
            List of sessions that were synced
        """
        self._log.info("Force syncing all sessions")
        synced = []
        
        for session in self.session_manager.registry.sessions.values():
            if session.is_active and session.state != SessionState.SYNCING:
                try:
                    await self._sync_session(session, "force_sync")
                    synced.append(session)
                except Exception as e:
                    self._log.error(
                        "Failed to force sync session",
                        session_id=session.session_id,
                        error=str(e),
                    )
        
        return synced

    @property
    def is_running(self) -> bool:
        """Check if monitor is running."""
        return self._running
