"""Use dummy credentials before the server creates its client at import time."""

import os

os.environ["BREWFATHER_API_USER_ID"] = "testuser"
os.environ["BREWFATHER_API_KEY"] = "testkey"
os.environ["BREWFATHER_MCP_MODE"] = "readwrite"
os.environ["BREWFATHER_MCP_DEBUG"] = "0"
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["BREWFATHER_MCP_CACHE_TTL_SECONDS"] = "30"
os.environ["BREWFATHER_MCP_REQUEST_BUDGET"] = "20"
