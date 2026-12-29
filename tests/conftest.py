"""Use dummy credentials before the server creates its client at import time."""

import os

os.environ["BREWFATHER_API_USER_ID"] = "testuser"
os.environ["BREWFATHER_API_KEY"] = "testkey"
os.environ["BREWFATHER_MCP_MODE"] = "readwrite"
