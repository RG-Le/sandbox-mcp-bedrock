"""Configuration management for Execution Sandbox MCP."""

from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class NetworkMode(str, Enum):
    """Network mode for Code Interpreter."""

    SANDBOX = "SANDBOX"  # No internet access
    PUBLIC = "PUBLIC"  # Full internet access
    VPC = "VPC"  # Custom VPC configuration


class StorageBackend(str, Enum):
    """Storage backend type."""

    LOCAL = "local"
    S3 = "s3"


class AccessMode(str, Enum):
    """Access mode for file operations."""

    LOCAL = "local"  # Only current conversation
    GLOBAL = "global"  # All user conversations


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # AWS Configuration
    aws_access_key_id: str = Field(default="", description="AWS Access Key ID")
    aws_secret_access_key: str = Field(default="", description="AWS Secret Access Key")
    aws_region: str = Field(default="us-east-1", description="AWS Region")

    # Code Interpreter Configuration
    code_interpreter_id: str = Field(..., description="ID of the AWS Code Interpreter resource")
    
    # Storage Configuration
    storage_backend: StorageBackend = Field(
        default=StorageBackend.LOCAL,
        description="Storage backend type",
    )
    local_storage_path: Path = Field(
        default=Path("./shared-storage"),
        description="Local storage path",
    )
    s3_bucket_name: str = Field(default="", description="S3 bucket name")
    s3_prefix: str = Field(default="users", description="S3 key prefix")

    # Storage Limits (in bytes, configured in MB)
    max_file_size_mb: int = Field(default=10, description="Max file size in MB")
    max_conversation_size_mb: int = Field(
        default=50, description="Max conversation storage in MB"
    )
    max_user_size_mb: int = Field(default=100, description="Max user storage in MB")

    # Session Configuration
    session_timeout_seconds: int = Field(
        default=900,
        ge=60,
        le=28800,
        description="Session timeout in seconds (AWS timeout)",
    )
    
    # Session Behavior Configuration
    auto_terminate_after_execution: bool = Field(
        default=False,
        description="If True, automatically terminate session after each code execution",
    )
    session_idle_timeout_seconds: int = Field(
        default=600,
        ge=60,
        le=28800,
        description="Idle timeout before auto-sync and warning (should be less than session_timeout)",
    )
    
    # Background Monitor Configuration
    enable_session_monitor: bool = Field(
        default=True,
        description="Enable background session monitor for auto-sync before timeout",
    )
    monitor_check_interval_seconds: int = Field(
        default=60,
        ge=10,
        le=300,
        description="How often the background monitor checks session states",
    )
    sync_before_timeout_seconds: int = Field(
        default=120,
        ge=30,
        le=600,
        description="Sync files this many seconds before AWS timeout",
    )

    # Logging
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(
        default="INFO",
        description="Logging level",
    )

    @field_validator("local_storage_path", mode="before")
    @classmethod
    def validate_path(cls, v: str | Path) -> Path:
        """Convert string to Path."""
        return Path(v)

    @property
    def max_file_size_bytes(self) -> int:
        """Get max file size in bytes."""
        return self.max_file_size_mb * 1024 * 1024

    @property
    def max_conversation_size_bytes(self) -> int:
        """Get max conversation size in bytes."""
        return self.max_conversation_size_mb * 1024 * 1024

    @property
    def max_user_size_bytes(self) -> int:
        """Get max user size in bytes."""
        return self.max_user_size_mb * 1024 * 1024

    def get_user_workspace_path(self, user_id: str, conv_id: str) -> Path:
        """Get the workspace path for a user's conversation."""
        return self.local_storage_path / "users" / user_id / conv_id / "workspace"

    def get_user_base_path(self, user_id: str) -> Path:
        """Get the base path for a user's storage."""
        return self.local_storage_path / "users" / user_id


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
