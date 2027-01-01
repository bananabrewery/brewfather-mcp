"""Keep checked-in documentation assets reproducible and usable without a browser."""

from pathlib import Path
from xml.etree import ElementTree

from scripts import render_docs

ROOT = Path(__file__).resolve().parents[1]


def test_documentation_charts_are_current():
    for relative, expected in render_docs.charts().items():
        assert (ROOT / "docs/assets" / relative).read_text(encoding="utf-8") == expected, (
            f"Regenerate {relative} with python scripts/render_docs.py"
        )


def test_documentation_graphics_have_accessible_descriptions():
    for asset in (ROOT / "docs/assets").rglob("*.svg"):
        svg = ElementTree.parse(asset).getroot()
        assert svg.get("role") == "img", asset
        labels = svg.attrib["aria-labelledby"].split()
        for tag in ("title", "desc"):
            node = svg.find(f"{{*}}{tag}")
            assert node is not None and node.text and node.get("id") in labels, asset
