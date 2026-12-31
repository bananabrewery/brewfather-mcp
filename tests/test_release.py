"""Checks for the release helpers, without any registry or GitHub access."""

from pathlib import Path

import pytest

from scripts import release

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("tag", ["v1.0", "v1.0.0-rc.1", "v01.0.0", "main", "v1.0.0\n"])
def test_stable_tags_only(tag):
    with pytest.raises(ValueError):
        release.version(tag)


def test_maintenance_release_never_rolls_back_aliases():
    tags = ["v1.9.9", "v1.10.0", "v2.0.0", "v3.0.0-beta", "other"]
    assert list(release.aliases("v1.9.8", tags)) == []
    assert list(release.aliases("v1.9.9", tags)) == ["1.9"]
    assert list(release.aliases("v1.10.0", tags)) == ["1.10", "1"]
    assert list(release.aliases("v2.0.0", tags)) == ["2.0", "2", "latest"]


def test_compose_assets(tmp_path):
    image = "ghcr.io/bananabrewery/brewfather-mcp:1.0.0"
    release.assets(ROOT, tmp_path, image)
    text = (tmp_path / "docker-compose.yaml").read_text()
    assert f"image: {image}\n" in text
    binding = "${BREWFATHER_MCP_BIND_IP:-127.0.0.1}"
    assert "build:" not in text and f"{binding}:8765:8765" in text
    assert f'BREWFATHER_MCP_PUBLISHED_IP: "{binding}"' in text
    assert "cap_drop:" in text and "no-new-privileges:true" in text
    assert (tmp_path / "env.example").read_bytes() == (ROOT / ".env.example").read_bytes()
    with pytest.raises(ValueError):
        release.compose("services: {}", image)


def test_nonempty_credentials_stop_publication(tmp_path):
    (tmp_path / ".env.example").write_text("BREWFATHER_API_USER_ID=test\nBREWFATHER_API_KEY=\n")
    with pytest.raises(ValueError, match="USER_ID"):
        release.assets(tmp_path, tmp_path, "image")


@pytest.mark.parametrize("line", [
    "  BREWFATHER_API_KEY=test",
    "export BREWFATHER_API_KEY=test",
    "BREWFATHER_API_KEY = test",
    "'BREWFATHER_API_KEY'=test",
    "BREWFATHER_API_KEY: test",
    "# BREWFATHER_API_KEY=test",
    "BREWFATHER_MCP_BEARER_TOKEN=test",
])
def test_hidden_duplicate_stops_release(tmp_path, line):
    template = (ROOT / ".env.example").read_text()
    (tmp_path / ".env.example").write_text(f"{template}\n{line}\n")
    with pytest.raises(ValueError, match="API_KEY|BEARER_TOKEN"):
        release.assets(tmp_path, tmp_path, "image")
    assert not (tmp_path / "env.example").exists()


def test_checksums_and_backfill(tmp_path):
    wheel = tmp_path / "example.whl"
    wheel.write_bytes(b"wheel")
    (tmp_path / ".env").write_text("ignored")
    release.checksums(tmp_path)
    original = (tmp_path / "SHA256SUMS").read_text()
    assert original == release.checksum(wheel) + "\n"
    release.assets(ROOT, tmp_path, "example:1.0.0")
    release.checksums(tmp_path)
    assert (tmp_path / "SHA256SUMS").read_text() == original
    assert (tmp_path / "SHA256SUMS.docker").read_text().splitlines() == [
        release.checksum(tmp_path / name) for name in ("docker-compose.yaml", "env.example")
    ]
    wheel.write_bytes(b"modified")
    with pytest.raises(ValueError, match="checksum"):
        release.checksums(tmp_path)
