"""Tests for access control."""

import pytest
from unittest.mock import AsyncMock, MagicMock

from src.access.controller import AccessController, AccessDecision
from src.access.modes import AccessContext, AccessMode


@pytest.fixture
def mock_storage():
    """Create a mock storage backend."""
    storage = MagicMock()
    storage.list_conversations = AsyncMock(return_value=["conv1", "conv2", "conv3"])
    return storage


@pytest.fixture
def controller(mock_storage):
    """Create an access controller with mock storage."""
    return AccessController(mock_storage)


class TestAccessContext:
    """Tests for AccessContext."""

    def test_create_context(self):
        """Test creating an access context."""
        print("\n[TEST: START] test_create_context")
        ctx = AccessContext(user_id="user1", conv_id="conv1")
        print(f"[TEST: STEP] Created context: {ctx.user_id}:{ctx.conv_id}")
        assert ctx.user_id == "user1"
        assert ctx.conv_id == "conv1"
        assert ctx.mode == AccessMode.LOCAL
        assert ctx.session_id is None
        print("[TEST: SUCCESS] Context properties validated")

    def test_with_mode(self):
        """Test creating context with different mode."""
        print("\n[TEST: START] test_with_mode")
        ctx = AccessContext(user_id="user1", conv_id="conv1", mode=AccessMode.LOCAL)
        print(f"[TEST: STEP] Original mode: {ctx.mode}")
        new_ctx = ctx.with_mode(AccessMode.GLOBAL)
        print(f"[TEST: STEP] New mode: {new_ctx.mode}")
        
        assert ctx.mode == AccessMode.LOCAL
        assert new_ctx.mode == AccessMode.GLOBAL
        assert new_ctx.user_id == ctx.user_id
        print("[TEST: SUCCESS] Mode transition validated")

    def test_with_session(self):
        """Test creating context with session."""
        ctx = AccessContext(user_id="user1", conv_id="conv1")
        new_ctx = ctx.with_session("session123")
        
        assert ctx.session_id is None
        assert new_ctx.session_id == "session123"

    def test_is_global_local(self):
        """Test mode checking properties."""
        print("\n[TEST: START] test_is_global_local")
        local_ctx = AccessContext(user_id="u", conv_id="c", mode=AccessMode.LOCAL)
        global_ctx = AccessContext(user_id="u", conv_id="c", mode=AccessMode.GLOBAL)
        
        print("[TEST: STEP] Checking local context")
        assert local_ctx.is_local
        assert not local_ctx.is_global
        
        print("[TEST: STEP] Checking global context")
        assert global_ctx.is_global
        assert not global_ctx.is_local
        print("[TEST: SUCCESS] Mode checks validated")


class TestAccessController:
    """Tests for AccessController."""

    def test_validate_context_valid(self, controller):
        """Test validating a valid context."""
        ctx = AccessContext(user_id="user1", conv_id="conv1")
        decision = controller.validate_context(ctx)
        
        assert decision.allowed
        assert decision.context == ctx

    def test_validate_context_missing_user(self, controller):
        """Test validation fails for missing user_id."""
        ctx = AccessContext(user_id="", conv_id="conv1")
        decision = controller.validate_context(ctx)
        
        assert not decision.allowed
        assert "user_id" in decision.reason.lower()

    def test_validate_context_missing_conv(self, controller):
        """Test validation fails for missing conv_id."""
        ctx = AccessContext(user_id="user1", conv_id="")
        decision = controller.validate_context(ctx)
        
        assert not decision.allowed
        assert "conv_id" in decision.reason.lower()

    def test_validate_context_path_traversal_user(self, controller):
        """Test validation blocks path traversal in user_id."""
        ctx = AccessContext(user_id="../admin", conv_id="conv1")
        decision = controller.validate_context(ctx)
        
        assert not decision.allowed
        assert "invalid" in decision.reason.lower()

    def test_validate_context_path_traversal_conv(self, controller):
        """Test validation blocks path traversal in conv_id."""
        ctx = AccessContext(user_id="user1", conv_id="../../secrets")
        decision = controller.validate_context(ctx)
        
        assert not decision.allowed

    @pytest.mark.asyncio
    async def test_check_file_access_same_conversation(self, controller):
        """Test access is allowed for same conversation."""
        print("\n[TEST: START] test_check_file_access_same_conversation")
        ctx = AccessContext(user_id="user1", conv_id="conv1", mode=AccessMode.LOCAL)
        
        print("[TEST: STEP] Requesting access to own conversation")
        decision = await controller.check_file_access(
            ctx, target_conv_id="conv1", file_path="file.txt", operation="read"
        )
        
        assert decision.allowed
        print("[TEST: SUCCESS] Access allowed as expected")

    @pytest.mark.asyncio
    async def test_check_file_access_local_mode_cross_conv(self, controller):
        """Test access denied for cross-conversation in local mode."""
        print("\n[TEST: START] test_check_file_access_local_mode_cross_conv")
        ctx = AccessContext(user_id="user1", conv_id="conv1", mode=AccessMode.LOCAL)
        
        print("[TEST: STEP] Requesting access to other conversation in local mode")
        decision = await controller.check_file_access(
            ctx, target_conv_id="conv2", file_path="file.txt", operation="read"
        )
        
        assert not decision.allowed
        assert "local mode" in decision.reason.lower()
        print(f"[TEST: SUCCESS] Access denied correctly: {decision.reason}")

    @pytest.mark.asyncio
    async def test_check_file_access_global_mode_read(self, controller):
        """Test read access allowed in global mode."""
        ctx = AccessContext(user_id="user1", conv_id="conv1", mode=AccessMode.GLOBAL)
        
        decision = await controller.check_file_access(
            ctx, target_conv_id="conv2", file_path="file.txt", operation="read"
        )
        
        assert decision.allowed

    @pytest.mark.asyncio
    async def test_check_file_access_global_mode_write_denied(self, controller):
        """Test write access denied to other conversations in global mode."""
        print("\n[TEST: START] test_check_file_access_global_mode_write_denied")
        ctx = AccessContext(user_id="user1", conv_id="conv1", mode=AccessMode.GLOBAL)
        
        print("[TEST: STEP] Requesting write access to other conversation in global mode")
        decision = await controller.check_file_access(
            ctx, target_conv_id="conv2", file_path="file.txt", operation="write"
        )
        
        assert not decision.allowed
        assert "write" in decision.reason.lower()
        print(f"[TEST: SUCCESS] Write access denied correctly: {decision.reason}")

    @pytest.mark.asyncio
    async def test_check_search_scope_local(self, controller):
        """Test search scope in local mode."""
        ctx = AccessContext(user_id="user1", conv_id="conv1", mode=AccessMode.LOCAL)
        
        allowed, conversations = await controller.check_search_scope(ctx)
        
        assert allowed
        assert conversations == ["conv1"]

    @pytest.mark.asyncio
    async def test_check_search_scope_global(self, controller):
        """Test search scope in global mode."""
        ctx = AccessContext(user_id="user1", conv_id="conv1", mode=AccessMode.GLOBAL)
        
        allowed, conversations = await controller.check_search_scope(ctx)
        
        assert allowed
        assert set(conversations) == {"conv1", "conv2", "conv3"}

    def test_require_mode_match(self, controller):
        """Test require_mode when mode matches."""
        ctx = AccessContext(user_id="u", conv_id="c", mode=AccessMode.GLOBAL)
        
        decision = controller.require_mode(ctx, AccessMode.GLOBAL)
        
        assert decision.allowed

    def test_require_mode_mismatch(self, controller):
        """Test require_mode when mode doesn't match."""
        ctx = AccessContext(user_id="u", conv_id="c", mode=AccessMode.LOCAL)
        
        decision = controller.require_mode(ctx, AccessMode.GLOBAL)
        
        assert not decision.allowed
        assert "global" in decision.reason.lower()
