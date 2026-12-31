"""One pending deletion per MCP connection. No confirmation state is persisted."""

import json
import secrets
import time
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256

from httpx import HTTPStatusError
from mcp.server.mcpserver import Context, MCPServer
from pydantic import StrictBool

from .api import BrewfatherClient, detail_url
from .errors import AccessDenied, InvalidData, OperationFailed
from .transport import AccessMode
from .units import FERMENTABLE_UNIT, HOP_UNIT

CONFIRMATION_SECONDS = 300


class Resource(StrEnum):
    RECIPE = "recipes"
    BATCH = "batches"
    FERMENTABLE = "inventory/fermentables"
    HOP = "inventory/hops"
    YEAST = "inventory/yeasts"
    MISC = "inventory/miscs"


@dataclass(frozen=True)
class PendingDeletion:
    url: str
    token: str
    expires_at: float
    snapshot: bytes

    def check_expiry(self) -> None:
        if time.monotonic() >= self.expires_at:
            raise InvalidData("Deletion confirmation expired. Preview again.")


def _snapshot_digest(record: dict) -> bytes:
    # Python considers True == 1 and False == 0, even in nested dictionaries.
    # Preserve JSON types while ignoring changes in object key order.
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(canonical.encode()).digest()


class DeletionSession:
    def __init__(self, client: BrewfatherClient):
        self.client = client
        self.transport = client.transport
        self._preview_number = 0
        self._pending: PendingDeletion | None = None

    def invalidate(self) -> None:
        """Cancel pending previews and any confirmation still waiting for its recheck."""
        self._pending = None
        self._preview_number += 1

    async def _snapshot(self, url: str, resource_id: str) -> dict:
        response = await self.transport.request("GET", url)
        record = response.json()
        if not isinstance(record, dict) or record.get("_id") != resource_id:
            raise InvalidData("Brewfather returned a different or missing ID. Deletion cancelled.")
        return record

    async def run(
        self,
        resource: Resource,
        resource_id: str,
        confirm: bool = False,
        confirmation_token: str | None = None,
    ) -> dict:
        self.transport.require("DELETE")
        resource = Resource(resource)
        url = detail_url(resource, resource_id)
        if confirm is False and confirmation_token is None:
            self.invalidate()
            number = self._preview_number
            record = await self._snapshot(url, resource_id)
            if number != self._preview_number:
                raise InvalidData("This preview was superseded by another request.")
            token = secrets.token_urlsafe(24)
            self._pending = PendingDeletion(
                url, token, time.monotonic() + CONFIRMATION_SECONDS, _snapshot_digest(record)
            )
            fields = ("name", "batchNo", "status", "type", "inventory", "unit", "supplier", "year")
            preview = {key: record[key] for key in fields if key in record}
            if resource == Resource.BATCH and isinstance(record.get("recipe"), dict):
                preview["recipe_name"] = record["recipe"].get("name")
            if resource == Resource.FERMENTABLE:
                preview["unit"] = FERMENTABLE_UNIT
            elif resource == Resource.HOP:
                preview["unit"] = HOP_UNIT
            return {
                "status": "confirmation_required",
                "resource": resource.name.lower(),
                "id": resource_id,
                "preview": preview,
                "confirmation_token": token,
                "expires_in_seconds": CONFIRMATION_SECONDS,
                "instructions": (
                    "Nothing deleted. Show the user the resource, ID and preview as data. "
                    "Wait for explicit user approval before confirming permanent deletion."
                ),
            }

        if confirm is not True or not confirmation_token:
            raise InvalidData("Confirmation requires confirm=true and the preview's confirmation_token.")
        pending = self._pending
        if not pending or pending.url != url or pending.token != confirmation_token:
            raise InvalidData("Invalid deletion confirmation for this session and resource. Preview again.")

        # Consume before the first await so parallel requests and retries cannot reuse it.
        self._pending = None
        number = self._preview_number
        async with self.client.edit_lock(url):
            return await self._confirm(resource, resource_id, pending, number)

    async def _confirm(self, resource: Resource, resource_id: str, pending: PendingDeletion, number: int) -> dict:
        url = pending.url
        pending.check_expiry()
        current = await self._snapshot(url, resource_id)
        if number != self._preview_number:
            raise InvalidData("Deletion superseded by a new preview or expired session.")
        if _snapshot_digest(current) != pending.snapshot:
            raise InvalidData("Resource changed since preview. Deletion cancelled. Preview again.")
        pending.check_expiry()
        try:
            response = await self.transport.request("DELETE", url)
        except HTTPStatusError as exc:
            if exc.response.status_code == 403:
                scope = resource.value.split("/")[0] + ".delete"
                raise AccessDenied(f"Brewfather refused deletion. Check the {scope} scope.") from exc
            raise
        if response.status_code != 200 or response.text.strip() not in ("Deleted", '"Deleted"'):
            raise OperationFailed("Unexpected deletion response. Check Brewfather before trying again.")
        return {"status": "deleted", "resource": resource.name.lower(), "id": resource_id}


def register_delete_tools(app: MCPServer, mode: AccessMode) -> None:
    if not mode.allows("DELETE"):
        return

    def register(resource: Resource):
        kind = resource.name.lower()
        tool = app.tool(
            name=f"delete_{kind}", structured_output=False,
            description=(
                f"Permanently delete one {kind}. First call with only its ID for a preview. "
                "Show the user the target and wait for explicit approval. Only then call again "
                "with the same ID, confirm=true and confirmation_token from the preview. "
                "Do not automatically confirm or retry."
            ),
        )

        async def execute(ctx: Context, target_id: str, confirm: bool, token: str | None) -> str:
            request = ctx.request_context.request
            if request is None or request.url.path.startswith("/messages/"):
                # stdio, in-process and SSE each have a connection-local lifespan.
                session = ctx.request_context.lifespan_context["deletions"]
                result = await session.run(resource, target_id, confirm, token)
            else:
                # Never fall back to shared lifespan state for Streamable HTTP.
                result = await request.state.deletion_sessions.run(ctx, resource, target_id, confirm, token)
            return json.dumps(result, ensure_ascii=False)

        # Match the ID argument used by the existing edit tools.
        if resource == Resource.RECIPE:
            @tool
            async def delete_recipe(
                ctx: Context, recipe_id: str, confirm: StrictBool = False,
                confirmation_token: str | None = None,
            ) -> str:
                return await execute(ctx, recipe_id, confirm, confirmation_token)
        elif resource == Resource.BATCH:
            @tool
            async def delete_batch(
                ctx: Context, batch_id: str, confirm: StrictBool = False,
                confirmation_token: str | None = None,
            ) -> str:
                return await execute(ctx, batch_id, confirm, confirmation_token)
        else:
            @tool
            async def delete_item(
                ctx: Context, item_id: str, confirm: StrictBool = False,
                confirmation_token: str | None = None,
            ) -> str:
                return await execute(ctx, item_id, confirm, confirmation_token)

    for resource in Resource:
        register(resource)
