# AWS Bedrock Execution Sandbox

A secure, isolated code execution environment built on AWS Bedrock AgentCore Code Interpreter. This project provides an MCP (Model Context Protocol) server and an interactive CLI playground for testing.

## Features

- **Secure Execution**: Runs code in isolated AWS Bedrock containers.
- **Session Management**: Maps sessions to Users and Conversations.
- **File System**: Supports uploading, downloading, and listing files.
- **Auto-Termination**: Configurable idle timeouts and strict cleanup policies.
- **Interactive Playground**: CLI tool to test features without an agent.

## Prerequisites

- Python 3.10+
- AWS Account with Bedrock AgentCore access
- AWS Credentials configured locally

## Installation

```bash
# Clone the repository
git clone <repo-url>
cd execution-sandbox-mcp

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

# Install dependencies
pip install -e ".[dev]"
```

## Configuration

1. Copy the example environment file:
   ```bash
   cp .env.example .env
   ```
2. Edit `.env` with your details:
   - `CODE_INTERPRETER_ID`: Your AWS Bedrock Code Interpreter Resource ID.
   - `AWS_REGION`: e.g., `us-east-1`
   - `AWS_ACCESS_KEY_ID`: Your Access Key
   - `AWS_SECRET_ACCESS_KEY`: Your Secret Key

## Usage

### Interactive Playground (Demo Mode)

To test the functionality without setting up an MCP client:

```bash
python playground/main.py
```

**Commands:**
- `session start`: Initialize a secure session in AWS.
- `exec`: Run Python code interactively.
- `files upload <path>`: Upload data files.
- `files download <name>`: Retrieve outputs.
- `status`: Check session health.

### MCP Server

To run the MCP server for Agent integration:

```bash
python src/server.py
```

## Security

- **Isolation**: Each session uses a distinct AWS container.
- **Cleanup**: The `SessionMonitor` runs in the background to terminate idle sessions and sync files before destruction.
