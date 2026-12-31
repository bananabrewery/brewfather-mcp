# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
"""Use dummy credentials before the server creates its client at import time."""

import json
import os
import re
from pathlib import Path

import pytest

os.environ["BREWFATHER_API_USER_ID"] = "testuser"
os.environ["BREWFATHER_API_KEY"] = "testkey"
os.environ["BREWFATHER_MCP_MODE"] = "readwrite"
os.environ["BREWFATHER_MCP_DEBUG"] = "0"
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["BREWFATHER_MCP_CACHE_TTL_SECONDS"] = "30"
os.environ["BREWFATHER_MCP_REQUEST_BUDGET"] = "20"
for setting in ("BIND_IP", "PUBLISHED_IP", "ALLOWED_HOSTS", "ALLOWED_ORIGINS", "BEARER_TOKEN"):
    os.environ.pop(f"BREWFATHER_MCP_{setting}", None)


@pytest.fixture(scope="session")
def documented_calls():
    reference = Path(__file__).resolve().parents[1] / "docs" / "tools.md"
    examples = {}
    rows = r"^\| `(\w+)` \| `(\{.*?\})` \|"
    for name, arguments in re.findall(rows, reference.read_text(encoding="utf-8"), re.MULTILINE):
        assert name not in examples, f"Duplicate example for {name}"
        examples[name] = json.loads(arguments)
    return examples
