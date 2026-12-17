#!/usr/bin/env python3
"""Generate the severity badges in assets/badges/."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"

FLAME_GLYPH = "M5.6 1.2C6.2 3.4 9 4.6 9 8a4 4 0 0 1-8 0c0-1.7 .9-2.7 1.7-3.4.1 1.3.7 2 1.4 2.3-.3-2 .4-4 1.5-5.7z"


def badge_svg(label: str, fill: str, edge: str, text: str, glyph: str) -> str:
    w, h = 42, 20
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{label}">
  <title>{label}</title>
  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="6" fill="{fill}" stroke="{edge}"/>
  <path d="{FLAME_GLYPH}" transform="translate(5 4.4) scale(1.1)" fill="{glyph}"/>
  <text x="27.5" y="14.2" text-anchor="middle" font-family="-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif" font-size="11.5" font-weight="700" fill="{text}">{label}</text>
</svg>
"""


# Text contrast on the fill (WCAG): P0 white on #A8101A 7.6:1, P1 white on #C2410C 5.2:1,
# P2 #3B1500 on #F5A524 9.5:1. Edges are darker shades so the badge holds its shape
# on both white and #0d1117 backgrounds.
BADGES = {
    "P0": ("#A8101A", "#6E070E", "#FFFFFF", "#FFB224"),
    "P1": ("#C2410C", "#7C2A06", "#FFFFFF", "#FFD27A"),
    "P2": ("#F5A524", "#B86E06", "#3B1500", "#C2410C"),
}


def main():
    (ASSETS / "badges").mkdir(parents=True, exist_ok=True)
    for label, (fill, edge, text, glyph) in BADGES.items():
        (ASSETS / "badges" / f"{label.lower()}.svg").write_text(badge_svg(label, fill, edge, text, glyph),
                                                                 encoding="utf-8")
    print("wrote", ", ".join(f"badges/{b.lower()}.svg" for b in BADGES))


if __name__ == "__main__":
    main()
