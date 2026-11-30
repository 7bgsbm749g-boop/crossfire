#!/usr/bin/env python3
"""Generate assets/logo.svg and assets/badges/*.svg.

The logo is an isometric tile with a groove and spots, cracked into displaced
shards with fire rising from the cracks. Run from the repo root:

    python3 assets/src/build_assets.py
    python3 assets/src/render_png.py      # PNG previews and assets/logo.png
"""

from __future__ import annotations

import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"

# Tile geometry: the four corners of the top face, and the slab depth.
T, R, B, L = (256, 170), (398, 252), (256, 334), (114, 252)
DEPTH = 48

# Top face colours of the charred tile, and its side faces.
TOP, LEFT_SIDE, RIGHT_SIDE = "#4A1410", "#1F0605", "#2E0A07"
GROOVE = "#FF8A1F"
MOULD = "#FFD9A0"


def lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


# Crack 1 runs from the back edge (T-R) to the front-left edge (L-B).
A = lerp(T, R, 0.30)
C = lerp(L, B, 0.84)
Z1, Z2, Z3, Z4 = (276, 222), (290, 247), (252, 278), (264, 303)
# Crack 2 branches from Z2 to the front-right edge (B-R).
D = lerp(R, B, 0.48)
Y1, Y2 = (312, 262), (318, 281)

SHARDS = {
    # name: (polygon, (dx, dy, rotation degrees))
    "back": ([A, R, D, Y2, Y1, Z2, Z1], (22, -20, 5)),
    "left": ([L, T, A, Z1, Z2, Z3, Z4, C], (-24, 4, -5)),
    "front": ([Z2, Y1, Y2, D, B, C, Z4, Z3], (12, 26, 4)),
}
DRAW_ORDER = ["back", "left", "front"]


def centroid(poly):
    xs, ys = zip(*poly)
    return sum(xs) / len(xs), sum(ys) / len(ys)


def pts(poly):
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in poly)


SIDES = [(T, R), (R, B), (B, L), (L, T)]


def on_outer_side(p, q):
    """True when edge p-q lies on one of the tile's outer sides (not a crack)."""
    for a, b in SIDES:
        cross = lambda z: (b[0] - a[0]) * (z[1] - a[1]) - (b[1] - a[1]) * (z[0] - a[0])
        if abs(cross(p)) < 1 and abs(cross(q)) < 1:
            return True
    return False


# Molten drips hang under the shard that owns that stretch of front edge.
DRIPS = {
    "left": ['<path d="M146 300 C146 340 130 350 133 374 C136 398 166 396 166 374 C166 352 154 342 158 302 Z" fill="#E8460F"/>',
             '<path d="M148 304 C148 336 140 346 142 366 C144 380 156 378 156 366 C156 350 150 342 154 306 Z" fill="#FFB224"/>'],
    "front": ['<path d="M300 352 C300 376 290 384 292 400 C294 418 316 416 316 400 C316 386 308 378 312 346 Z" fill="#E8460F"/>'],
}


def shard_svg(name, poly, move):
    dx, dy, rot = move
    cx, cy = centroid(poly)
    walls = []
    n = len(poly)
    # Extrude every edge downwards; the top face drawn last hides the back walls.
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        ex, ey = q[0] - p[0], q[1] - p[1]
        if on_outer_side(p, q):
            colour = LEFT_SIDE if ex * ey > 0 else RIGHT_SIDE
        else:
            colour = "url(#molten)"  # broken faces glow from the fire inside
        quad = [p, q, (q[0], q[1] + DEPTH), (p[0], p[1] + DEPTH)]
        walls.append(f'<polygon points="{pts(quad)}" fill="{colour}"/>')
    bottom = [(x, y + DEPTH) for x, y in poly]
    # Cracks glow on the walls that face the gaps.
    drips = "".join(DRIPS.get(name, []))
    return f"""
  <g transform="translate({dx} {dy}) rotate({rot} {cx:.1f} {cy:.1f})">
    <clipPath id="clip-{name}"><polygon points="{pts(poly)}"/></clipPath>
    {drips}
    <polygon points="{pts(bottom)}" fill="{LEFT_SIDE}"/>
    {"".join(walls)}
    <polygon points="{pts(poly)}" fill="url(#top)" stroke="#170403" stroke-width="2" stroke-linejoin="round"/>
    <g clip-path="url(#clip-{name})">
      <path d="M300 226 L256 201 L174 248 L256 295 L322 257 L282 234 L250 252" fill="none"
            stroke="{GROOVE}" stroke-width="16" stroke-linejoin="round" stroke-linecap="round" filter="url(#hot)"/>
      <circle cx="196" cy="226" r="9" fill="{MOULD}"/>
      <circle cx="214" cy="212" r="5" fill="{MOULD}"/>
      <circle cx="330" cy="222" r="6" fill="{MOULD}"/>
      <polygon points="{pts(poly)}" fill="url(#rim-{name})"/>
    </g>
  </g>"""


def flame_path(x, y, w, h, lean=0.0):
    """A single flame tongue with its base centred on (x, y)."""
    tx, ty = x + lean, y - h
    return (f"M{x - w / 2:.1f} {y:.1f}"
            f" C{x - w / 2:.1f} {y - h * 0.45:.1f} {tx - w * 0.22:.1f} {y - h * 0.62:.1f} {tx:.1f} {ty:.1f}"
            f" C{tx + w * 0.12:.1f} {y - h * 0.6:.1f} {x + w / 2:.1f} {y - h * 0.42:.1f} {x + w / 2:.1f} {y:.1f}"
            f" Q{x:.1f} {y + w * 0.32:.1f} {x - w / 2:.1f} {y:.1f}Z")


def flame(x, y, w, h, lean=0.0):
    layers = [("#C4161C", 1.0, 1.0), ("#FF5A14", 0.74, 0.8), ("#FFB224", 0.48, 0.58), ("#FFE89A", 0.24, 0.34)]
    out = []
    for colour, ws, hs in layers:
        out.append(f'<path d="{flame_path(x, y + 2, w * ws, h * hs, lean * hs)}" fill="{colour}"/>')
    return "".join(out)


# Flames placed along the cracks after shards move (screen space inside the scaled group).
BACK_FLAMES = [  # rise from the back opening of crack 1, above and behind the tile
    (292, 196, 70, 150, -10),
    (262, 194, 46, 106, -18),
    (322, 190, 40, 92, 14),
]
FRONT_FLAMES = [  # lick out of the front mouths of the cracks
    (240, 334, 34, 64, -6),
    (330, 304, 28, 50, 8),
    (278, 262, 22, 40, 2),
]


def logo_svg() -> str:
    rims = "".join(
        f'<linearGradient id="rim-{n}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FF6A13" stop-opacity="0"/>'
        f'<stop offset="1" stop-color="#FF6A13" stop-opacity="0.18"/></linearGradient>' for n in SHARDS)
    shards = "".join(shard_svg(n, *SHARDS[n]) for n in DRAW_ORDER)
    crack_glow = (f'<polyline points="{pts([A, Z1, Z2, Z3, Z4, C])}" fill="none" stroke="#FFB224" stroke-width="30" '
                  f'stroke-linejoin="round" stroke-linecap="round" filter="url(#blur)"/>'
                  f'<polyline points="{pts([Z2, Y1, Y2, D])}" fill="none" stroke="#FFB224" stroke-width="24" '
                  f'stroke-linejoin="round" stroke-linecap="round" filter="url(#blur)"/>')
    back = "".join(flame(*f) for f in BACK_FLAMES)
    front = "".join(flame(*f) for f in FRONT_FLAMES)
    sparks = "".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="#FFC14A"/>'
                     for x, y, r in ((188, 120, 4), (350, 104, 3.5), (228, 74, 3), (378, 160, 3), (150, 168, 2.5)))
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512" role="img" aria-label="crossfire">
  <title>crossfire</title>
  <defs>
    <radialGradient id="bg" cx="50%" cy="62%" r="70%">
      <stop offset="0" stop-color="#7A1A0C"/>
      <stop offset="0.5" stop-color="#3F0B07"/>
      <stop offset="1" stop-color="#1A0504"/>
    </radialGradient>
    <linearGradient id="molten" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#FFC24A"/>
      <stop offset="0.45" stop-color="#FF6A13"/>
      <stop offset="1" stop-color="#8E160C"/>
    </linearGradient>
    <linearGradient id="top" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#5A1A13"/>
      <stop offset="1" stop-color="{TOP}"/>
    </linearGradient>
    {rims}
    <filter id="blur" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="9"/></filter>
    <filter id="hot" x="-20%" y="-20%" width="140%" height="140%">
      <feGaussianBlur in="SourceGraphic" stdDeviation="3" result="b"/>
      <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
  </defs>
  <circle cx="256" cy="256" r="256" fill="url(#bg)"/>
  <circle cx="256" cy="256" r="251" fill="none" stroke="#B3300F" stroke-width="10" opacity="0.7"/>
  <g transform="translate(256 300) scale(1.12) translate(-256 -276)">
    <ellipse cx="262" cy="300" rx="150" ry="70" fill="#FF5A14" opacity="0.35" filter="url(#blur)"/>
    {crack_glow}
    <g>{back}</g>
    {shards}
    <g>{front}</g>
  </g>
  {sparks}
</svg>
"""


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
    (ASSETS / "logo.svg").write_text(logo_svg(), encoding="utf-8")
    for label, (fill, edge, text, glyph) in BADGES.items():
        (ASSETS / "badges" / f"{label.lower()}.svg").write_text(badge_svg(label, fill, edge, text, glyph),
                                                                 encoding="utf-8")
    print("wrote", ASSETS / "logo.svg", "and", ", ".join(f"badges/{b.lower()}.svg" for b in BADGES))


if __name__ == "__main__":
    main()
