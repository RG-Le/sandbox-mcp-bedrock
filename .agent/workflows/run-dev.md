---
description: How to run the Execution Sandbox MCP server for development
---

# Running the Development Server

// turbo-all

## Prerequisites

1. Ensure Python 3.11+ is installed
2. Create and activate virtual environment:

```powershell
python -m venv .venv
.venv\Scripts\activate
```

3. Install dependencies:

```powershell
pip install -e .
```

4. Copy and configure environment:

```powershell
cp .env.example .env
# Edit .env with your AWS credentials
```

## Running the Server

### Option 1: Direct Python Module

```powershell
python -m src.server
```

### Option 2: Installed Command

```powershell
execution-sandbox-mcp
```

### Option 3: With Debug Logging

```powershell
$env:LOG_LEVEL="DEBUG"; python -m src.server
```

## Testing with MCP Inspector

1. Install MCP Inspector:

```powershell
npx @anthropic/mcp-inspector
```

2. Connect to the server and test tools

## Common Issues

### AWS Credentials Error

Ensure `.env` has valid AWS credentials:
```env
AWS_ACCESS_KEY_ID=your_key
AWS_SECRET_ACCESS_KEY=your_secret
AWS_REGION=us-east-1
```

### Module Not Found

Make sure you installed in editable mode:
```powershell
pip install -e .
```
