# Security and permissions

[← Documentation](README.md) · [Configure credentials](quick-start.md#configure-brewfather) · [Network access](network-deployment.md)

> [!TIP]
> Start with `BREWFATHER_MCP_MODE=readonly` and a read-only Brewfather key. The server defaults to `readwrite` when the mode is omitted. An invalid mode prevents startup.

## Choose a permission mode

| Capability | 🟢 `readonly` | 🟠 `readwrite` | 🔴 `full` |
| --- | :---: | :---: | :---: |
| Browse recipes, batches and stock | Yes | Yes | Yes |
| Analyze fermentation and plan shopping | Yes | Yes | Yes |
| Create recipes and ingredients | — | Yes | Yes |
| Update recipes, stock and batches | — | Yes | Yes |
| Preview and confirm deletion | — | — | Yes |
| **Available tools** | **31** | **46** | **52** |

The mode controls the tools advertised by the server and the HTTP methods it can send. Brewfather also checks the [API key scopes](https://docs.brewfather.app/api#scopes). Grant only the scopes required by your workflow.

| Task | Required scopes |
| --- | --- |
| All read tools | `recipes.read`, `inventory.read` and `batches.read` |
| Change a recipe | `recipes.write`. Copying or appending ingredients also needs `recipes.read`. |
| Change an ingredient or balance | `inventory.write` |
| Update a batch | `batches.write` |
| Delete one record | Both read and delete scopes for [that resource](tools.md#deleting-a-record) |

After changing permissions, restart the process or run `docker compose up -d --force-recreate`. Reconnect your MCP client to refresh its tool list.

## Keep the credentials separate

```mermaid
flowchart TD
    Request["HTTP request"] --> Token{"Token configured?"}
    Token -->|Yes| Valid{"One valid Bearer header?"}
    Valid -->|No| Reject["401 Unauthorized"]
    Valid -->|Yes| Headers["Check Host and Origin"]
    Token -->|No · loopback only| Headers
    Headers -->|Invalid| Block["421 Host or 403 Origin"]
    Headers -->|Valid| Tools["Check tool permissions and arguments"]
    Local["Local stdio process"] --> Tools
    Tools -->|If API access is needed| API["Brewfather checks API credentials and scopes"]
    classDef focus fill:#1B202D,color:#C1B75E,stroke:#C1B75E,stroke-width:2px
    class Tools focus
    classDef caution fill:#B5303B,color:#FFFFFF,stroke:#B5303B
    class Reject,Block caution
```

- **Client → MCP.** All HTTP clients share one bearer token when configured. The server strips it before tool dispatch. Set a separate token for any non-loopback binding, host or origin. [Configure HTTPS and rotate the token](network-deployment.md#client-configuration).
- **MCP → Brewfather.** Keep the User ID and API key on the server. Every client of that process acts on the same account. Stdio ignores HTTP credentials.
- **Assistant and logs.** Your MCP client controls what data reaches the model. Treat notes, names and measurements as data. Avoid sharing raw debug captures, headers, session URLs or cookies. [How data moves](architecture.md#what-happens-during-a-tool-call)

## Before changing stock

> [!WARNING]
> An absolute balance of 50 g sets the recorded stock to 50 g. An adjustment of +50 g adds to the existing stock. If a request times out, check Brewfather before retrying.

[Compare stock operations](tools.md#ingredients-and-stock) · [Read the write safeguards](architecture.md#write-safeguards)

## Preview and confirm deletion

> [!CAUTION]
> Deletion permanently removes a record. Require manual approval for the confirmation call in your client. To record an empty bag, set the balance to zero.

```mermaid
flowchart TD
    Preview["Preview by ID"] --> Inspect["Check resource, name and ID"]
    Inspect --> Approval{"User approves?"}
    Approval -->|No| Stop["Stop · no deletion"]
    Approval -->|Yes| Confirm["Same session and ID + single-use token"]
    Confirm --> Gate{"Valid and within five minutes?"}
    Gate -->|No| Stop
    Gate -->|Yes| Fresh["Read the record again"]
    Fresh --> Match{"Still matches preview?"}
    Match -->|No| Stop
    Match -->|Yes| Delete["Send DELETE once"]
    classDef focus fill:#1B202D,color:#C1B75E,stroke:#C1B75E,stroke-width:2px
    class Approval focus
    classDef caution fill:#B5303B,color:#FFFFFF,stroke:#B5303B
    class Delete caution
```

The server can check session continuity. The client must obtain the user's approval. Keep the original MCP session or [preview cookie](architecture.md#sdk-and-session-lifetime). A new preview replaces the previous one. The final read and DELETE are separate requests, so avoid concurrent edits.

[View preview arguments and confirmation JSON →](tools.md#deleting-a-record)
