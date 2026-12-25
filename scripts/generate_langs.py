"""
Fetch public non-forked repository language statistics from the GitHub REST API
and render a minimal, palette-matched donut chart SVG for GitHub profile README.

Zero external dependencies (Python standard library only).
Never logs or exposes GITHUB_TOKEN.
Gracefully preserves the previous SVG if the API fails or returns empty data.
"""

from __future__ import annotations

import html
import json
import math
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "uttarasudeep").strip()
OUTPUT_PATH = Path(__file__).resolve().parent.parent / "assets" / "top-langs.svg"

# Custom palette matching the Code Garden aesthetic
BG_COLOR = "#141118"
TEXT_PRIMARY = "#F5EBDD"      # Warm Cream
TEXT_MUTED = "#CBB7BE"        # Soft Muted Rose-Cream
PALETTE = [
    "#792F49",  # Burgundy
    "#B96882",  # Dusty Rose
    "#E9AFC0",  # Blush Pink
    "#F5EBDD",  # Warm Cream
    "#64866C",  # Botanical Sage
]
OTHER_COLOR = "#4E3A46"       # Muted deep plum-charcoal for overflow slice
RING_TRACK = "#221B26"

MAX_PRIMARY_LANGS = 5
REQUEST_TIMEOUT = 20


def _headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "uttarasudeep-profile-langs/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _get_json(url: str) -> tuple[object, str | None]:
    req = urllib.request.Request(url, headers=_headers())
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        link_header = resp.headers.get("Link")
    next_url = None
    if link_header:
        match = re.search(r'<([^>]+)>;\s*rel="next"', link_header)
        if match:
            next_url = match.group(1)
    return data, next_url


def fetch_language_bytes(username: str) -> dict[str, int]:
    """Aggregate language byte counts across all non-forked public repositories."""
    totals: dict[str, int] = defaultdict(int)
    url: str | None = (
        f"https://api.github.com/users/{username}/repos?type=owner&per_page=100"
    )
    repo_count = 0

    while url:
        repos, url = _get_json(url)
        if not isinstance(repos, list):
            raise ValueError("Unexpected response format from GitHub repos API.")

        for repo in repos:
            if not isinstance(repo, dict):
                continue
            if repo.get("fork") or repo.get("private"):
                continue
            languages_url = repo.get("languages_url")
            if not languages_url:
                continue
            repo_count += 1
            langs, _ = _get_json(languages_url)
            if not isinstance(langs, dict):
                continue
            for lang, num_bytes in langs.items():
                if isinstance(num_bytes, (int, float)) and num_bytes > 0:
                    totals[str(lang)] += int(num_bytes)

    print(f"Scanned {repo_count} non-forked public repositories for '{username}'.")
    return dict(totals)


def compute_segments(totals: dict[str, int], max_primary: int = MAX_PRIMARY_LANGS) -> list[tuple[str, float, str]]:
    """Return list of (name, percentage, hex_color) sorted descending by byte share."""
    total_bytes = sum(v for v in totals.values() if v > 0)
    if total_bytes <= 0:
        return []

    sorted_items = sorted(
        ((k, v) for k, v in totals.items() if v > 0),
        key=lambda item: (-item[1], item[0].lower()),
    )

    primary = sorted_items[:max_primary]
    remainder = sorted_items[max_primary:]

    segments: list[tuple[str, float, str]] = []
    for idx, (lang, num_bytes) in enumerate(primary):
        pct = (num_bytes / total_bytes) * 100.0
        color = PALETTE[idx % len(PALETTE)]
        segments.append((lang, pct, color))

    other_bytes = sum(v for _, v in remainder)
    if other_bytes > 0:
        pct = (other_bytes / total_bytes) * 100.0
        if pct >= 0.1:
            segments.append(("Other", pct, OTHER_COLOR))

    # Normalize tiny rounding drift only if needed while keeping raw shares accurate
    return segments


def render_donut_svg(segments: list[tuple[str, float, str]]) -> str:
    """Build a clean, compact, accessible SVG donut chart with legend."""
    width = 460
    height = 176
    cx, cy = 96, 88
    radius = 54
    stroke_width = 18
    circumference = 2.0 * math.pi * radius

    # Subtle gap between donut segments only when there are multiple slices
    total_pct = sum(pct for _, pct, _ in segments) or 100.0
    gap = 1.6 if len(segments) > 1 else 0.0

    arc_elements: list[str] = [
        f'  <circle cx="{cx}" cy="{cy}" r="{radius}" fill="none" stroke="{RING_TRACK}" stroke-width="{stroke_width}"/>'
    ]

    offset = 0.0
    for lang, pct, color in segments:
        seg_len = (pct / total_pct) * circumference
        draw_len = max(seg_len - gap, 0.5)
        aria_label = html.escape(f"{lang}: {pct:.1f}%")
        arc_elements.append(
            f'  <circle cx="{cx}" cy="{cy}" r="{radius}" fill="none" '
            f'stroke="{color}" stroke-width="{stroke_width}" '
            f'stroke-dasharray="{draw_len:.2f} {circumference:.2f}" '
            f'stroke-dashoffset="{-offset:.2f}" '
            f'transform="rotate(-90 {cx} {cy})">'
            f'<title>{aria_label}</title></circle>'
        )
        offset += seg_len

    # Center text inside donut hole
    lang_count = len(segments)
    center_label = "language" if lang_count == 1 else "languages"
    center_elements = [
        f'  <text x="{cx}" y="{cy - 2}" text-anchor="middle" fill="{TEXT_PRIMARY}" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', Helvetica, Arial, sans-serif" font-size="18" font-weight="600">{lang_count}</text>',
        f'  <text x="{cx}" y="{cy + 14}" text-anchor="middle" fill="{TEXT_MUTED}" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', Helvetica, Arial, sans-serif" font-size="10" letter-spacing="0.4">{center_label}</text>',
    ]

    # Balanced legend positioned neatly beside the donut chart
    legend_x = 196
    pct_x = 428
    row_height = 22
    legend_block_h = (len(segments) - 1) * row_height
    start_y = cy - (legend_block_h / 2) + 4.0

    legend_elements: list[str] = []
    for idx, (lang, pct, color) in enumerate(segments):
        y = start_y + idx * row_height
        safe_lang = html.escape(lang)
        # Keep long language names tidy
        if len(safe_lang) > 20:
            safe_lang = html.escape(lang[:19] + "…")
        legend_elements.append(
            f'  <circle cx="{legend_x}" cy="{y - 4:.1f}" r="4.5" fill="{color}"/>'
        )
        legend_elements.append(
            f'  <text x="{legend_x + 14}" y="{y:.1f}" fill="{TEXT_PRIMARY}" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', Helvetica, Arial, sans-serif" font-size="13" font-weight="500">{safe_lang}</text>'
        )
        legend_elements.append(
            f'  <text x="{pct_x}" y="{y:.1f}" text-anchor="end" fill="{TEXT_MUTED}" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', Helvetica, Arial, sans-serif" font-size="12.5" font-variant-numeric="tabular-nums">{pct:.1f}%</text>'
        )

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-labelledby="langs-title langs-desc">',
        f'  <title id="langs-title">Most Used Languages for {html.escape(USERNAME)}</title>',
        f'  <desc id="langs-desc">Donut chart displaying language share across public non-forked GitHub repositories for {html.escape(USERNAME)}.</desc>',
        f'  <rect width="{width}" height="{height}" rx="10" fill="{BG_COLOR}"/>',
        *arc_elements,
        *center_elements,
        *legend_elements,
        '</svg>',
    ]
    return "\n".join(lines) + "\n"


def write_svg_safely(svg_content: str, output_path: Path) -> None:
    """Validate XML well-formedness and write atomically so broken output never overwrites."""
    ET.fromstring(svg_content)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=output_path.parent,
        prefix=".tmp-langs-",
        suffix=".svg",
        delete=False,
    ) as tmp:
        tmp.write(svg_content)
        tmp_path = Path(tmp.name)
    tmp_path.replace(output_path)


def main() -> int:
    try:
        totals = fetch_language_bytes(USERNAME)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        print(
            f"Warning: could not fetch GitHub language stats ({type(exc).__name__}: {exc}). "
            f"Keeping existing {OUTPUT_PATH.name} unchanged.",
            file=sys.stderr,
        )
        return 1

    segments = compute_segments(totals)
    if not segments:
        print(
            f"Warning: no language byte data found for '{USERNAME}'. "
            f"Keeping existing {OUTPUT_PATH.name} unchanged.",
            file=sys.stderr,
        )
        return 1

    svg = render_donut_svg(segments)
    write_svg_safely(svg, OUTPUT_PATH)

    summary = ", ".join(f"{name} {pct:.1f}%" for name, pct, _ in segments)
    print(f"Updated {OUTPUT_PATH}: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
