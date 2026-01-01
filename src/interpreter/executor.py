"""Code execution wrapper with result handling."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import structlog

from .client import CodeInterpreterClient

logger = structlog.get_logger()


class ExecutionStatus(str, Enum):
    """Code execution status."""

    SUCCESS = "success"
    ERROR = "error"
    TIMEOUT = "timeout"


@dataclass
class ExecutionResult:
    """Result of a code execution."""

    status: ExecutionStatus
    output: str = ""
    error: str | None = None
    execution_time_ms: float = 0.0
    files_created: list[str] = field(default_factory=list)
    files_modified: list[str] = field(default_factory=list)
    return_value: Any = None
    raw_response: dict[str, Any] = field(default_factory=dict)
    executed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def is_success(self) -> bool:
        """Check if execution was successful."""
        return self.status == ExecutionStatus.SUCCESS

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "status": self.status.value,
            "output": self.output,
            "error": self.error,
            "execution_time_ms": self.execution_time_ms,
            "files_created": self.files_created,
            "files_modified": self.files_modified,
            "return_value": self.return_value,
            "executed_at": self.executed_at.isoformat(),
        }


class CodeExecutor:
    """High-level code execution wrapper."""

    # Supported languages and their configurations
    SUPPORTED_LANGUAGES = {
        "python": {
            "extensions": [".py"],
            "default": True,
        },
        "javascript": {
            "extensions": [".js", ".mjs"],
            "default": False,
        },
        "typescript": {
            "extensions": [".ts"],
            "default": False,
        },
    }

    def __init__(self, client: CodeInterpreterClient) -> None:
        """Initialize executor.

        Args:
            client: Code Interpreter client
        """
        self.client = client
        self._log = logger.bind(component="code_executor")

    def validate_language(self, language: str) -> str:
        """Validate and normalize language name.

        Args:
            language: Language name to validate

        Returns:
            Normalized language name

        Raises:
            ValueError: If language is not supported
        """
        language = language.lower().strip()
        if language not in self.SUPPORTED_LANGUAGES:
            supported = ", ".join(self.SUPPORTED_LANGUAGES.keys())
            raise ValueError(f"Unsupported language: {language}. Supported: {supported}")
        return language

    async def execute(
        self,
        session_id: str,
        code: str,
        language: str = "python",
    ) -> ExecutionResult:
        """Execute code in the interpreter session.

        Args:
            session_id: Session to execute in
            code: Code to execute
            language: Programming language

        Returns:
            ExecutionResult with output and status
        """
        log = self._log.bind(session_id=session_id, language=language)

        # Validate language
        try:
            language = self.validate_language(language)
        except ValueError as e:
            return ExecutionResult(
                status=ExecutionStatus.ERROR,
                error=str(e),
            )

        log.info("Executing code", code_length=len(code))

        import time
        start_time = time.perf_counter()

        try:
            # Execute code
            response = await self.client.invoke(
                session_id=session_id,
                code=code,
                language=language,
            )

            execution_time = (time.perf_counter() - start_time) * 1000

            # Parse response
            result = self._parse_response(response, execution_time)
            log.info(
                "Execution complete",
                status=result.status.value,
                execution_time_ms=result.execution_time_ms,
            )
            return result

        except Exception as e:
            execution_time = (time.perf_counter() - start_time) * 1000
            log.error("Execution failed", error=str(e))
            return ExecutionResult(
                status=ExecutionStatus.ERROR,
                error=str(e),
                execution_time_ms=execution_time,
            )

    def _parse_response(
        self,
        response: dict[str, Any],
        execution_time: float,
    ) -> ExecutionResult:
        """Parse the interpreter response into ExecutionResult.

        Args:
            response: Raw response from interpreter
            execution_time: Execution time in milliseconds

        Returns:
            Parsed ExecutionResult
        """
        # Extract standard fields from response
        output = ""
        error = None
        status = ExecutionStatus.SUCCESS
        files_created = []
        files_modified = []
        return_value = None

        # Handle streaming response if present
        if "stream" in response:
            for event in response["stream"]:
                if "output" in event:
                    output += event["output"].get("content", "")
                if "error" in event:
                    error = event["error"].get("message", str(event["error"]))
                    status = ExecutionStatus.ERROR
                if "files" in event:
                    for file_event in event["files"]:
                        if file_event.get("type") == "created":
                            files_created.append(file_event.get("name", ""))
                        elif file_event.get("type") == "modified":
                            files_modified.append(file_event.get("name", ""))
                if "result" in event:
                    return_value = event["result"]

        # Handle non-streaming response
        else:
            output = response.get("output", "")
            if response.get("error"):
                error = response["error"]
                status = ExecutionStatus.ERROR
            return_value = response.get("result")
            files_created = response.get("filesCreated", [])
            files_modified = response.get("filesModified", [])

        return ExecutionResult(
            status=status,
            output=output,
            error=error,
            execution_time_ms=execution_time,
            files_created=files_created,
            files_modified=files_modified,
            return_value=return_value,
            raw_response=response,
        )

    async def execute_with_context(
        self,
        session_id: str,
        code: str,
        context: dict[str, Any] | None = None,
        language: str = "python",
    ) -> ExecutionResult:
        """Execute code with pre-defined context variables.

        Args:
            session_id: Session to execute in
            code: Code to execute
            context: Variables to inject into execution context
            language: Programming language

        Returns:
            ExecutionResult with output and status
        """
        if not context:
            return await self.execute(session_id, code, language)

        # Only Python supports context injection for now
        if language != "python":
            return await self.execute(session_id, code, language)

        # Generate context setup code
        context_code = self._generate_context_setup(context)
        full_code = f"{context_code}\n\n{code}"

        return await self.execute(session_id, full_code, language)

    def _generate_context_setup(self, context: dict[str, Any]) -> str:
        """Generate Python code to set up context variables.

        Args:
            context: Variables to inject

        Returns:
            Python code string
        """
        import json

        lines = ["# Context variables injected by executor"]
        for name, value in context.items():
            # Serialize value to Python literal
            if isinstance(value, str):
                lines.append(f'{name} = """{value}"""')
            elif isinstance(value, (int, float, bool, type(None))):
                lines.append(f"{name} = {value!r}")
            else:
                # Use JSON for complex types
                json_value = json.dumps(value)
                lines.append(f"import json; {name} = json.loads('{json_value}')")

        return "\n".join(lines)

    async def run_script_file(
        self,
        session_id: str,
        filename: str,
        language: str | None = None,
    ) -> ExecutionResult:
        """Execute a script file already uploaded to the session.

        Args:
            session_id: Session containing the file
            filename: Name of the script file
            language: Override language detection

        Returns:
            ExecutionResult with output and status
        """
        # Detect language from file extension if not provided
        if not language:
            language = self._detect_language(filename)

        if language == "python":
            code = f"exec(open('{filename}').read())"
        elif language == "javascript":
            code = f"require('./{filename}')"
        elif language == "typescript":
            # TypeScript needs compilation first
            code = f"""
import {{ execSync }} from 'child_process';
execSync('npx ts-node {filename}', {{ stdio: 'inherit' }});
"""
        else:
            return ExecutionResult(
                status=ExecutionStatus.ERROR,
                error=f"Cannot run file with extension: {filename}",
            )

        return await self.execute(session_id, code, language)

    def _detect_language(self, filename: str) -> str:
        """Detect language from filename extension.

        Args:
            filename: File name to check

        Returns:
            Detected language name
        """
        import os

        _, ext = os.path.splitext(filename)
        ext = ext.lower()

        for lang, config in self.SUPPORTED_LANGUAGES.items():
            if ext in config["extensions"]:
                return lang

        # Default to Python
        return "python"
