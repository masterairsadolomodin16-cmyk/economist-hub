"""Build the Economist Hub brand assets from the supplied artwork.

The source artwork is a square 1024x1024 JPEG.  This script derives the two
runtime assets the terminal needs:

* ``static/icon.png``  - the page icon and the hero mark.
* ``static/icon.ico``  - the Windows icon for the shortcut and the app window.

The build is idempotent and never touches stored economic data.

Usage::

    python scripts/build_brand_assets.py [source-image]
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"

PNG_SIZE = 512
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)

#: Where the original artwork was supplied from, used when no path is given.
DEFAULT_SEARCH_DIRS = [
    Path.home() / ".minimax" / "v2" / "assets",
]


def find_source(explicit: str | None) -> Path:
    """Locate the source artwork."""
    if explicit:
        path = Path(explicit).expanduser()
        if not path.exists():
            raise SystemExit(f"source artwork not found: {path}")
        return path

    for directory in DEFAULT_SEARCH_DIRS:
        if not directory.exists():
            continue
        for candidate in sorted(directory.rglob("*Icon*")):
            if candidate.suffix.lower() in {".jpeg", ".jpg", ".png", ".webp"}:
                return candidate
    raise SystemExit(
        "no source artwork found - pass the path to the original image "
        "as the first argument"
    )


def build(source: Path) -> tuple[Path, Path]:
    """Write the PNG and ICO derivatives and return their paths."""
    STATIC.mkdir(parents=True, exist_ok=True)

    with Image.open(source) as original:
        image = original.convert("RGBA")

        # Normalise to a square so the mark is never letterboxed.
        side = max(image.size)
        square = Image.new("RGBA", (side, side), (11, 17, 32, 255))
        square.paste(image, ((side - image.width) // 2, (side - image.height) // 2), image)

        png_path = STATIC / "icon.png"
        square.resize((PNG_SIZE, PNG_SIZE), Image.LANCZOS).save(png_path, "PNG")

        ico_path = STATIC / "icon.ico"
        square.save(ico_path, "ICO", sizes=[(size, size) for size in ICO_SIZES])

    return png_path, ico_path


def main(argv: list[str]) -> int:
    source = find_source(argv[1] if len(argv) > 1 else None)
    png_path, ico_path = build(source)
    print(f"source : {source}")
    print(f"png    : {png_path} ({png_path.stat().st_size:,} bytes)")
    print(f"ico    : {ico_path} ({ico_path.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
