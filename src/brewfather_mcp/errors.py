"""Expected failures whose messages are safe for MCP clients and logs.

Use only local descriptions, field names and policy limits. Never include a
request URL, a record, a credential or the text of an upstream exception.
"""


class InvalidData(ValueError):
    """The request or the Brewfather response violates a domain constraint."""


class OperationFailed(RuntimeError):
    """A limit was reached or the result of a write could not be verified."""


class AccessDenied(PermissionError):
    """An operation is blocked by local policy or a missing scope."""
