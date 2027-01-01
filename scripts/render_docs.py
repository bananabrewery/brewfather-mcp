"""Render the documentation charts from fixed, reproducible examples.

Run with Python 3.13 or later. No API credentials, network or graphics libraries
are needed. Timings are historical snapshots from docs/performance.md.
"""

from html import escape
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "docs" / "assets"
NAVY = "#1B202D"
GOLD = "#C1B75E"
RED = "#B5303B"
WHITE = "#FFFFFF"
MUTED = "#CED0D5"
GRID = "#393E49"


def label(x, y, value, size=20, color=WHITE, *, bold=False, anchor="start"):
    weight = "600" if bold else "400"
    return (
        f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
        f'font-weight="{weight}" fill="{color}">{escape(str(value))}</text>'
    )


def bar(x, y, width, height, color, radius=5):
    return (
        f'<rect x="{x}" y="{y}" width="{width:g}" height="{height}" '
        f'rx="{radius}" fill="{color}"/>'
    )


def chart(height, title, description, body):
    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="880" '
        f'height="{height}" viewBox="0 0 880 {height}" role="img" aria-labelledby="title desc">',
        f'<title id="title">{escape(title)}</title>',
        f'<desc id="desc">{escape(description)}</desc>',
        bar(0, 0, 880, height, NAVY, 16),
        '<g font-family="Poppins, Arial, Helvetica, sans-serif">',
        *body,
        '</g>',
        '</svg>',
    ]
    return "\n".join(lines) + "\n"


def chart_heading(title):
    return [bar(32, 32, 32, 5, RED, 2.5), label(78, 44, title, 26, bold=True)]


def comparison(title, left, right):
    """Two comparisons with independent zero-based scales and explicit units."""
    body = [*chart_heading(title), bar(440, 68, 1, 150, GRID)]
    desc = []
    for x, (heading, first, second, unit) in zip((30, 470), (left, right), strict=True):
        body.append(label(x, 88, heading, 21, GOLD, bold=True))
        for y, (name, value) in zip((125, 190), (first, second), strict=True):
            desc.append(f"{heading}, {name} {value} {unit}.")
            body.extend([
                label(x, y, name, 19, MUTED),
                label(x + 380, y, f"{value} {unit}", 20, bold=True, anchor="end"),
                bar(x, y + 11, 380, 15, GRID),
                bar(x, y + 11, 380 * value / max(first[1], second[1]), 15,
                    GOLD if y == 190 else MUTED),
            ])
    return chart(246, title, " ".join(desc), body)


def shopping():
    ipa, pale, stock = 65, 40, 80
    needed = 2 * ipa + pale
    buy = needed - stock
    body = [
        *chart_heading("Citra  /  Three batches"),
        label(846, 46, f"{needed} g required", 23, GOLD, bold=True, anchor="end"),
    ]
    for y, parts in [
        (75, [("IPA", ipa, MUTED), ("IPA", ipa, MUTED), ("Pale ale", pale, WHITE)]),
        (145, [("In stock", stock, GOLD), ("Buy", buy, RED)]),
    ]:
        x = 34
        for name, amount, color in parts:
            width = 812 * amount / needed
            body.append(bar(round(x), y, round(width) - 2, 55, color))
            body.append(label(round(x + width / 2), y + 35, f"{name} · {amount} g",
                              20, WHITE if color == RED else NAVY, bold=True, anchor="middle"))
            x += width
    return chart(231, "Citra for three batches", f"Use {stock} g once and buy {buy} g.", body)


def gravity():
    body = [
        *chart_heading("House IPA  /  Sensor A"),
        label(846, 46, "48 hours  ·  5 samples", 20, GOLD, bold=True, anchor="end"),
        label(34, 87, "Specific gravity", 18, MUTED),
    ]
    for i, sg in enumerate(("1.013", "1.012", "1.011")):
        y = 116 + 59 * i
        body.extend([label(34, y + 7, sg, 19, MUTED), bar(108, y, 700, 1, GRID)])
    points = [(110 + i * 174, 116 + 59 * (13 - value))
              for i, value in enumerate((13, 12, 12, 12, 12))]
    path = " ".join(f"{x},{y}" for x, y in points)
    body.append(f'<polyline points="{path}" stroke="{GOLD}" stroke-width="4" fill="none"/>')
    for (x, y), hour in zip(points, ("−48 h", "−36 h", "−24 h", "−12 h", "Now"), strict=True):
        body.extend([
            f'<circle cx="{x}" cy="{y}" r="7" stroke="{GOLD}" stroke-width="4" fill="{NAVY}"/>',
            label(x, 268, hour, 19, MUTED, anchor="middle"),
        ])
    body.append(label(34, 314, "Range 0.001 SG   /   Longest gap 12 h   /   Within tolerance", 20, GOLD))
    return chart(342, "Gravity over 48 hours",
                 "1.013 followed by four readings of 1.012, twelve hours apart.", body)


def charts():
    return {
        "charts/requests.svg": comparison(
            "Inventory  /  API requests",
            ("40 items · one summary", ("Original", 44), ("Brewfather MCP", 4), "calls"),
            ("400 items · seven summaries", ("Cache off", 56), ("30 s cache", 8), "calls"),
        ),
        "charts/sensors.svg": comparison(
            "20,000 readings  /  Development benchmarks",
            ("Median processing time", ("Before", 89.89), ("After", 50.48), "ms"),
            ("Peak traced allocations", ("Before", 9.78), ("After", 4.08), "MiB"),
        ),
        "examples/citra.svg": shopping(),
        "examples/gravity.svg": gravity(),
    }


if __name__ == "__main__":
    for relative, svg in charts().items():
        target = ASSETS / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(svg, encoding="utf-8")
