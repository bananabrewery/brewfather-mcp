# Docker Compose

[← Documentation](README.md) · [Project home](../README.md)

Use Docker with Compose v2 on a Linux AMD64 or ARM64 host, or Docker Desktop. This setup publishes only to the host's loopback interface. For connections from other devices, follow the [network guide](network-deployment.md).

```mermaid
flowchart LR
    Client["MCP client"] -->|"localhost · 8765"| Port["Docker port"]
    Port --> Server["Brewfather MCP"]
    Config["Private .env"] -.->|Settings| Server
    Server -->|HTTPS| API["Brewfather API"]
    classDef focus fill:#1B202D,color:#C1B75E,stroke:#C1B75E,stroke-width:2px
    class Server focus
```

## Use the published image

From **Assets** in the [latest release](https://github.com/bananabrewery/brewfather-mcp/releases/latest), download these two files into the same empty directory.

1. [`docker-compose.yaml`](https://github.com/bananabrewery/brewfather-mcp/releases/latest/download/docker-compose.yaml) defines the service and pins the Docker image to that release. Keep this filename.
2. [`.env.example`](https://github.com/bananabrewery/brewfather-mcp/releases/latest/download/env.example) is the configuration template. GitHub lists it as `.env.example` but downloads it as `env.example`. Save it as `.env.example` **with the leading dot**.

You can also run these commands to download both files with the correct names.

```bash
mkdir brewfather-mcp-docker && cd brewfather-mcp-docker &&
  curl -fsSL https://github.com/bananabrewery/brewfather-mcp/releases/latest/download/docker-compose.yaml -o docker-compose.yaml &&
  curl -fsSL https://github.com/bananabrewery/brewfather-mcp/releases/latest/download/env.example -o .env.example
```

[Configure Brewfather](quick-start.md#configure-brewfather) in this directory before starting the service. Start Docker Desktop or the Docker daemon.

```bash
docker compose pull
docker compose up -d
docker compose ps
```

The [GHCR image](https://github.com/bananabrewery/brewfather-mcp/pkgs/container/brewfather-mcp) supports Linux on AMD64 and ARM64. The tag `ghcr.io/bananabrewery/brewfather-mcp:1.3.0` pins this release. Tags `1.3`, `1` and `latest` follow newer stable releases in their respective series. To upgrade a pinned installation, download the new Compose file, keep your `.env`, then repeat the commands above.

## Build from source

[Clone the repository and configure credentials](quick-start.md). Use the repository's `docker-compose.yaml` and `Dockerfile`. The standalone release file only references a published image.

```bash
docker compose up -d --build
docker compose ps
```

## Verify and operate

Expect `brewfather-mcp` to be running with `127.0.0.1:8765` published. [Run a connection check](clients.md#check-the-connection). If it keeps restarting, inspect the logs before changing the port.

Choose **Streamable HTTP** at `http://127.0.0.1:8765/mcp` or **SSE** at `http://127.0.0.1:8765/sse`. Compose publishes the port on loopback by default. The process listens on all interfaces inside the container. For a LAN address or reverse proxy, configure [the binding, token and allowed headers](network-deployment.md). The container runs in the background with the `unless-stopped` restart policy.

| Task | Command |
| --- | --- |
| Follow logs (Ctrl+C exits the log viewer) | `docker compose logs -f --tail=100 brewfather-mcp` |
| Stop and keep the container | `docker compose stop` |
| Start the stopped container | `docker compose start` |
| Apply changes to `.env` | `docker compose up -d --force-recreate` |
| Rebuild after source changes (clone only) | `docker compose up -d --build` |
| Stop and remove the container and Compose network | `docker compose down` |

---

[Next · Connect a client →](clients.md) · [All guides](README.md)
