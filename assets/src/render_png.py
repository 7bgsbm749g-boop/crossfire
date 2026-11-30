#!/usr/bin/env python3
"""Render assets/logo.png and badge previews with headless Chrome.

    python3 assets/src/render_png.py [--preview-dir DIR]

Writes assets/logo.png (512x512, transparent corners). With --preview-dir it also
writes logo previews and the badges on light and dark GitHub backgrounds.
Chrome runs with a throwaway profile directory that is removed afterwards.
"""

from __future__ import annotations

import argparse
import base64
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"


def chrome() -> str:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("Chrome or Chromium is required to render PNGs")


def shot(html: str, out: Path, w: int, h: int, transparent: bool = True) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(html, encoding="utf-8")
        cmd = [chrome(), "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
               f"--user-data-dir={Path(tmp) / 'profile'}", f"--window-size={w},{h}",
               f"--screenshot={out}", page.as_uri()]
        if transparent:
            cmd.insert(2, "--default-background-color=00000000")
        subprocess.run(cmd, check=True, capture_output=True, timeout=60)


def data_uri(path: Path) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(path.read_bytes()).decode()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview-dir")
    args = ap.parse_args()
    logo = data_uri(ASSETS / "logo.svg")
    base = "<style>html,body{margin:0;background:transparent}</style>"
    shot(f'{base}<img src="{logo}" width="512" height="512" style="display:block">', ASSETS / "logo.png", 512, 512)
    print("wrote", ASSETS / "logo.png")
    if not args.preview_dir:
        return
    out = Path(args.preview_dir)
    out.mkdir(parents=True, exist_ok=True)
    sizes = "".join(f'<img src="{logo}" width="{s}" height="{s}" style="margin:12px;border-radius:{s // 5}px">'
                    for s in (256, 96, 40, 20))
    for theme, bg, fg in (("light", "#ffffff", "#1f2328"), ("dark", "#0d1117", "#e6edf3")):
        badges = "".join(
            f'<div style="margin:10px 0;font:14px -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:{fg}">'
            f'<img src="{data_uri(ASSETS / "badges" / f"p{i}.svg")}" height="20" style="vertical-align:top"> '
            f'<b>Example P{i} finding title</b></div>' for i in range(3))
        html = (f'<body style="margin:0;padding:16px;background:{bg}">{sizes}'
                f'<div style="padding:8px 12px">{badges}</div></body>')
        shot(html, out / f"preview-{theme}.png", 720, 470, transparent=False)
        print("wrote", out / f"preview-{theme}.png")


if __name__ == "__main__":
    main()
