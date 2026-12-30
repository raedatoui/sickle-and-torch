#!/usr/bin/env python3
"""
cover_place.py — Place a pre-made cover spread onto a DriveThruRPG template
===============================================================================
Takes a source cover PDF (already a full spread with bleed) and places it
onto a DriveThruRPG cover template at the correct bleed zone position.

Usage
-----
  python cover_place.py SOURCE_COVER.pdf \
      --template ColorPF-7x10.pdf \
      --prefix "MyBook_7x10" \
      --pdfx

Requirements
------------
  pip install pypdf pdf2image numpy pillow --break-system-packages
"""

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np

try:
    from pypdf import PdfReader, PdfWriter, Transformation
    from pypdf.generic import (
        BooleanObject,
        DecodedStreamObject,
        DictionaryObject,
        NameObject,
        RectangleObject,
    )
except ImportError:
    sys.exit("ERROR: pypdf not found. Run: pip install pypdf --break-system-packages")

try:
    from pdf2image import convert_from_path
except ImportError:
    sys.exit("ERROR: pdf2image not found. Run: pip install pdf2image --break-system-packages")


def pts(inches: float) -> float:
    return inches * 72.0


def detect_bleed_zone(template_pdf: str, dpi: int = 150):
    """Auto-detect the blue bleed zone boundaries in a DriveThruRPG cover template."""
    img = convert_from_path(template_pdf, dpi=dpi)[0]
    arr = np.array(img)
    w_px, h_px = img.size
    blue = (arr[:, :, 0] < 180) & (arr[:, :, 1] < 230) & (arr[:, :, 2] > 210)
    rows = np.where(blue.any(axis=1))[0]
    cols = np.where(blue.any(axis=0))[0]
    px2pt = 72.0 / dpi
    x0 = cols[0]  * px2pt
    x1 = cols[-1] * px2pt
    y0 = (h_px - rows[-1]) * px2pt
    y1 = (h_px - rows[0])  * px2pt
    return x0, y0, x1, y1


def convert_to_pdfx(pdf_path: str):
    """Convert a PDF to PDF/X-1a in-place using Ghostscript."""
    tmp = pdf_path + ".tmp.pdf"
    pdfx_def = str(Path(__file__).parent / "PDFX1a_def.ps")
    cmd = [
        "gs", "-dPDFX=1", "-dBATCH", "-dNOPAUSE", "-dQUIET",
        "-dNOOUTERSAVE",
        "-sDEVICE=pdfwrite",
        "-sColorConversionStrategy=CMYK",
        "-dProcessColorModel=/DeviceCMYK",
        "-dPDFSETTINGS=/prepress",
        "-dCompatibilityLevel=1.4",
        "-dAutoRotatePages=/None",
        "-dHaveTransparency=false",
        f"-sOutputFile={tmp}",
        pdfx_def,
        pdf_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  ERROR converting {pdf_path}: {result.stderr}")
        return
    Path(tmp).replace(pdf_path)
    print(f"  Converted → {pdf_path} (PDF/X-1a, CMYK)")


def prepend_white_backing(page):
    """Lay an opaque, no-ink (CMYK 0,0,0,0) rectangle UNDER the page content.

    Some source covers contain transparent areas (stencil /Mask, soft masks,
    overprinted whites). On white paper those read as paper, but when the cover
    is composited on top of the DriveThruRPG template they reveal the template's
    guide copy. Backing the artwork with opaque white makes transparent areas
    render as paper white, never the template beneath.
    """
    mb = page.mediabox
    L, B = float(mb.left), float(mb.bottom)
    W, H = float(mb.width), float(mb.height)

    # ExtGState forcing overprint off so the white knocks out cleanly.
    res = page["/Resources"].get_object()
    if "/ExtGState" not in res:
        res[NameObject("/ExtGState")] = DictionaryObject()
    res["/ExtGState"].get_object()[NameObject("/GSwb")] = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/ExtGState"),
            NameObject("/OP"): BooleanObject(False),
            NameObject("/op"): BooleanObject(False),
        }
    )

    white = (
        f"q /GSwb gs 0 0 0 0 k {L:.4f} {B:.4f} {W:.4f} {H:.4f} re f Q\n"
    ).encode("latin-1")
    old = page.get_contents()
    old_data = old.get_data() if old is not None else b""
    new = DecodedStreamObject()
    new.set_data(white + old_data)
    page[NameObject("/Contents")] = new


def place_cover(source_pdf: str, template_pdf: str, out_path: str, bleed: float = 0.125):
    BL = pts(bleed)

    # Load template
    t_reader = PdfReader(template_pdf)
    tmpl = t_reader.pages[0]
    tmb = tmpl.mediabox
    DOC_W = float(tmb.width)
    DOC_H = float(tmb.height)

    # Detect bleed zone
    bx0, by0, bx1, by1 = detect_bleed_zone(template_pdf)
    zone_w = bx1 - bx0
    zone_h = by1 - by0
    print(f"  Template: {DOC_W/72:.4f}\" x {DOC_H/72:.4f}\"")
    print(f"  Bleed zone: {zone_w/72:.4f}\" x {zone_h/72:.4f}\" at ({bx0:.2f}, {by0:.2f})")

    # Load source cover
    reader = PdfReader(source_pdf)
    src_page = reader.pages[0]
    smb = src_page.mediabox
    src_w = float(smb.width)
    src_h = float(smb.height)
    print(f"  Source: {src_w/72:.4f}\" x {src_h/72:.4f}\"")

    # Scale source to fit bleed zone
    sx = zone_w / src_w
    sy = zone_h / src_h
    print(f"  Scale: {sx:.6f} x {sy:.6f}")

    # Transform: scale and translate to bleed zone origin
    src_left = float(smb.left)
    src_bottom = float(smb.bottom)
    e = -sx * src_left + bx0
    f = -sy * src_bottom + by0
    xform = Transformation((sx, 0, 0, sy, e, f))

    # Back the artwork with opaque white BEFORE transforming, so any transparent
    # areas of the source reveal paper white instead of the template guide copy.
    prepend_white_backing(src_page)

    src_page.add_transformation(xform)
    src_page.mediabox = RectangleObject([0, 0, DOC_W, DOC_H])

    # Merge: template + source on top
    tmpl.merge_page(src_page)

    # Set boxes
    MEDIA = RectangleObject([0, 0, DOC_W, DOC_H])
    TRIM = RectangleObject([bx0 + BL, by0 + BL, bx1 - BL, by1 - BL])
    tmpl.mediabox = MEDIA
    tmpl.bleedbox = MEDIA
    tmpl.trimbox = TRIM

    writer = PdfWriter()
    writer.add_page(tmpl)
    with open(out_path, "wb") as f:
        writer.write(f)

    print(f"  Saved → {out_path}")
    print(f"  Final size: {DOC_W/72:.4f}\" x {DOC_H/72:.4f}\"")


def main():
    p = argparse.ArgumentParser(
        description="Place a cover spread onto a DriveThruRPG template.",
    )
    p.add_argument("source", help="Source cover PDF (already a full spread)")
    p.add_argument("--template", required=True, help="DriveThruRPG cover template PDF")
    p.add_argument("--prefix", default=None, help="Output filename prefix")
    p.add_argument("--pdfx", action="store_true", help="Convert to PDF/X-1a")
    args = p.parse_args()

    src = Path(args.source)
    pfx = args.prefix or src.stem
    out_path = src.parent / f"{pfx}_COVER.pdf"

    print(f"\n{'='*60}")
    print(f"Source   : {src}")
    print(f"Template : {args.template}")
    print(f"Output   : {out_path}")
    print(f"{'='*60}")

    print("\n[Placing cover]")
    place_cover(str(src), args.template, str(out_path))

    if args.pdfx:
        print("\n[PDF/X-1a Conversion]")
        convert_to_pdfx(str(out_path))

    print("\nDone.\n")


if __name__ == "__main__":
    main()
