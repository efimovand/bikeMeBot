"""Build transparent SVGs alongside the final, hand-retouched orange JPEGs.

    uv run trace_silhouettes.py
    uv run trace_silhouettes.py media/bikes/yamaha/mt07/mt07_silhouette.jpg

Run locally after retouching. Deploy both files, keeping the JPEG path in the DB.
"""
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow>=10", "potracer==0.0.4", "numpy>=1.26"]
# ///
from pathlib import Path
import sys

import potrace
from PIL import Image, ImageFilter


def point(p):
    return f"{p.x:.2f} {p.y:.2f}"


def trace(source: Path):
    with Image.open(source) as image:
        # JPEG stores chroma at lower resolution. Trace luma, not RGB edges.
        mask = image.convert("L").filter(ImageFilter.GaussianBlur(1))
    box = mask.point(lambda v: 255 if v >= 78 else 0).getbbox()
    if not box:
        raise ValueError(f"No silhouette in {source}")
    mask = mask.crop(box)
    curves = potrace.Bitmap(mask.point(lambda v: 0 if v >= 78 else 255)).trace(
        turdsize=12, alphamax=1.12, opttolerance=0.55
    )
    paths = []
    for curve in curves:
        path = [f"M{point(curve.start_point)}"]
        for s in curve:
            if s.is_corner:
                path.append(f"L{point(s.c)} {point(s.end_point)}")
            else:
                path.append(f"C{point(s.c1)} {point(s.c2)} {point(s.end_point)}")
        paths.append("".join(path) + "Z")
    if not paths:
        raise ValueError(f"Empty trace for {source}")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-2 -2 {mask.width+4} {mask.height+4}">\n'
           f'  <path fill="#e8660a" fill-rule="evenodd" d="{chr(10).join(paths)}"/>\n</svg>\n')
    source.with_suffix(".svg").write_text(svg, encoding="utf-8")


if __name__ == "__main__":
    files = list(map(Path, sys.argv[1:])) or sorted(
        (Path(__file__).parent / "media/bikes").rglob("*_silhouette.jpg")
    )
    for file in files:
        if not file.name.endswith("_silhouette.jpg"):
            raise ValueError(f"Expected *_silhouette.jpg, got {file}")
        trace(file)
    print(f"SVGs built: {len(files)}")
