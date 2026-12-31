"""Validate a stable release and prepare the files for GitHub and GHCR."""

import argparse
import hashlib
import re
import subprocess
import tomllib
from pathlib import Path

TAG = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", re.ASCII)


def version(tag):
    match = TAG.fullmatch(tag)
    if not match:
        raise ValueError("Expected a stable tag like v1.2.3")
    return tuple(map(int, match.groups()))


def aliases(tag, tags):
    """Keep a maintenance release from moving newer floating tags backwards."""
    current = version(tag)
    newer = [version(t) for t in tags if TAG.fullmatch(t) and version(t) > current]
    for size in (2, 1, 0):
        if not any(t[:size] == current[:size] for t in newer):
            yield ".".join(map(str, current[:size])) or "latest"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def validate(tag):
    version(tag)
    sha = git("rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}")
    git("merge-base", "--is-ancestor", sha, "refs/remotes/origin/main")
    project = tomllib.loads(git("show", f"{sha}:pyproject.toml"))["project"]
    if project["version"] != tag[1:]:
        raise ValueError("Tag and pyproject.toml version differ")
    return sha


def compose(source, image):
    # Keep the source service's ports, environment, logging and security settings.
    result, count = re.subn(
        r"^    image: brewfather-mcp:local\n    build:\n(?:      [^\n]+\n)+",
        f"    image: {image}\n", source, flags=re.MULTILINE,
    )
    if count != 1 or re.search(r"^\s*build:", result, re.MULTILINE):
        raise ValueError("Check the source Compose service before publishing")
    return result


def assets(source, output, image):
    text = (source / ".env.example").read_text()
    for name in ("BREWFATHER_API_USER_ID", "BREWFATHER_API_KEY", "BREWFATHER_MCP_BEARER_TOKEN"):
        # Ship only the canonical empty placeholder. Dotenv and Compose
        # accept other forms, including quoted names and export prefixes.
        mentions = [line for line in text.splitlines() if name in line]
        if mentions != [f"{name}="]:
            raise ValueError(f"{name} must be empty")
    (output / "env.example").write_text(text)
    (output / "docker-compose.yaml").write_text(
        compose((source / "docker-compose.yaml").read_text(), image)
    )


def checksums(output):
    files = sorted(
        p for p in output.iterdir()
        if p.name in ("docker-compose.yaml", "env.example") or p.name.endswith((".whl", ".tar.gz"))
    )
    manifest = output / "SHA256SUMS"
    # Preserve the original Python checksums on releases predating Docker assets.
    if manifest.exists():
        original = manifest.read_text().splitlines()
        for line in original:
            if line not in [checksum(p) for p in files]:
                raise ValueError("An existing checksum does not match the release")
        files = [p for p in files if checksum(p) not in original]
        manifest = output / "SHA256SUMS.docker"
    if files:
        manifest.write_text("".join(checksum(p) + "\n" for p in files))


def checksum(path):
    return f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["validate", "aliases", "assets", "checksums"])
    parser.add_argument("tag", type=str)
    parser.add_argument("--source", type=Path, default=Path("source"))
    parser.add_argument("--output", type=Path, default=Path("dist"))
    parser.add_argument("--image")
    args = parser.parse_args()
    version(args.tag)
    if args.command == "validate":
        print(validate(args.tag))
    elif args.command == "aliases":
        print(" ".join(aliases(args.tag, git("tag", "--list").splitlines())))
    elif args.command == "assets":
        if not args.image:
            parser.error("--image is required")
        assets(args.source, args.output, f"{args.image}:{args.tag[1:]}")
    else:
        checksums(args.output)


if __name__ == "__main__":
    main()
