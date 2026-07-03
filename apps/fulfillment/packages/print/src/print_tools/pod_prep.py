#!/usr/bin/env python3
"""
pod_prep.py — DriveThruRPG Print-on-Demand PDF Prep Tool
=========================================================
Produces two submission-ready files from a single source PDF:
  1. Cover PDF  — page 1 of source, placed on a DriveThruRPG cover template
  2. Interior PDF — all remaining pages, scaled to trim + bleed

Usage
-----
  python pod_prep.py SOURCE.pdf \
      --trim 7x10 \
      --cover-template ColorPF-7x10.pdf \
      --spine 0.083 \
      --bleed 0.125 \
      --out-dir ./output

Arguments
---------
  source              Source PDF (page 1 = cover, remaining = interior)
  --trim WxH          Trim size in inches, e.g. 7x10 or 8.5x11
  --cover-template    DriveThruRPG cover template PDF (download from Publisher Hub)
  --spine             Spine width in inches (default 0.083; use 0 for saddle-stitch)
  --bleed             Bleed in inches (default 0.125)
  --out-dir           Output directory (default: same as source)
  --prefix            Output filename prefix (default: source filename stem)
  --cover-only        Only produce the cover file
  --interior-only     Only produce the interior file

Requirements
------------
  pip install pypdf reportlab pdf2image numpy pillow --break-system-packages
"""

import argparse
import io
import subprocess
import sys
from pathlib import Path

import numpy as np

try:
    from pypdf import PdfReader, PdfWriter, Transformation
    from pypdf.generic import RectangleObject
except ImportError:
    sys.exit("ERROR: pypdf not found. Run: pip install pypdf --break-system-packages")

try:
    from reportlab.pdfgen import canvas as rlcanvas
except ImportError:
    sys.exit("ERROR: reportlab not found. Run: pip install reportlab --break-system-packages")

try:
    from pdf2image import convert_from_path
except ImportError:
    sys.exit("ERROR: pdf2image not found. Run: pip install pdf2image --break-system-packages")


# ── Helpers ──────────────────────────────────────────────────────────────────

def pts(inches: float) -> float:
    return inches * 72.0


def detect_bleed_zone(template_pdf: str, dpi: int = 150):
    """
    Auto-detect the blue bleed zone boundaries in a DriveThruRPG cover template.
    Returns (x0, y0, x1, y1) in PDF pts (origin bottom-left).
    """
    img = convert_from_path(template_pdf, dpi=dpi)[0]
    arr = np.array(img)
    w_px, h_px = img.size

    # Light blue bleed markers: low R, mid G, high B
    blue = (arr[:, :, 0] < 180) & (arr[:, :, 1] < 230) & (arr[:, :, 2] > 210)
    rows = np.where(blue.any(axis=1))[0]
    cols = np.where(blue.any(axis=0))[0]

    px2pt = 72.0 / dpi
    x0 = cols[0]  * px2pt
    x1 = cols[-1] * px2pt
    # PDF y is flipped
    y0 = (h_px - rows[-1]) * px2pt
    y1 = (h_px - rows[0])  * px2pt
    return x0, y0, x1, y1


def build_page_transform(src_page, trim_w_pts, trim_h_pts, bleed_pts,
                          place_x, place_y, left_bleed=True):
    """
    Return a Transformation CTM that:
      - Scales the source page content to the target trim size
      - Positions it at (place_x, place_y) in the destination coordinate system
      - Optionally includes left-side bleed (interior pages: no; cover wrap: no)
    """
    stb = src_page.trimbox
    src_tl = float(stb.left)
    src_tb = float(stb.bottom)
    src_tw = float(stb.width)
    src_th = float(stb.height)

    sx = trim_w_pts / src_tw
    sy = trim_h_pts / src_th

    x_off = src_tl - (bleed_pts if left_bleed else 0)
    y_off = src_tb - bleed_pts   # bottom bleed → y=0 in destination

    e = -sx * x_off + place_x
    f = -sy * y_off + place_y
    return Transformation((sx, 0, 0, sy, e, f))


# ── Cover ─────────────────────────────────────────────────────────────────────

def make_cover(source_pdf: str, template_pdf: str,
               trim_w: float, trim_h: float,
               spine: float, bleed: float,
               out_path: str):
    """
    Place source page 0 (front cover) and last page (back cover) onto
    the DriveThruRPG cover template.
    """
    TW = pts(trim_w)
    TH = pts(trim_h)
    BL = pts(bleed)
    SP = pts(spine)

    reader   = PdfReader(source_pdf)
    t_reader = PdfReader(template_pdf)
    tmpl     = t_reader.pages[0]
    tmb      = tmpl.mediabox
    DOC_W    = float(tmb.width)
    DOC_H    = float(tmb.height)

    # Auto-detect bleed zone from template
    bx0, by0, bx1, by1 = detect_bleed_zone(template_pdf)
    print(f"  Template bleed zone: x={bx0:.2f}–{bx1:.2f}  y={by0:.2f}–{by1:.2f} pts")

    # Fold line = where front cover trim starts (left edge)
    fold_x = bx0 + BL + TW + SP

    print(f"  Fold line at x={fold_x:.3f} pts ({fold_x/72:.4f}\")")
    print(f"  Front cover artwork placed at x={fold_x:.3f}, y={by0:.3f}")

    # ── Step 1: Black fill for entire bleed zone (back + spine + front) ──────
    buf = io.BytesIO()
    c   = rlcanvas.Canvas(buf, pagesize=(DOC_W, DOC_H))
    c.setFillColorRGB(0, 0, 0)
    c.rect(bx0, by0, bx1 - bx0, by1 - by0, fill=1, stroke=0)
    c.save()
    buf.seek(0)
    black_page = PdfReader(buf).pages[0]
    # Remove Helvetica font reference added by reportlab
    if "/Resources" in black_page and "/Font" in black_page["/Resources"]:
        del black_page["/Resources"]["/Font"]

    # ── Step 2: Front cover (page 0) — place at fold_x, by0 ─────────────────
    front_page  = reader.pages[0]
    front_xform = build_page_transform(
        front_page, TW, TH, BL,
        place_x=fold_x, place_y=by0,
        left_bleed=False   # spine side has no bleed
    )
    front_page.add_transformation(front_xform)
    front_page.mediabox = RectangleObject([0, 0, DOC_W, DOC_H])

    # ── Step 2b: Back cover (last page) — place at bx0, by0 ───────────────
    back_page  = reader.pages[-1]
    back_x = bx0  # back cover starts at left edge of bleed zone
    back_xform = build_page_transform(
        back_page, TW, TH, BL,
        place_x=back_x, place_y=by0,
        left_bleed=True   # outside edge has bleed
    )
    back_page.add_transformation(back_xform)
    back_page.mediabox = RectangleObject([0, 0, DOC_W, DOC_H])

    print(f"  Back cover artwork placed at x={back_x:.3f}, y={by0:.3f}")

    # ── Step 3: Composite: template → black fill → back cover → front cover ─
    tmpl.merge_page(black_page)
    tmpl.merge_page(back_page)
    tmpl.merge_page(front_page)

    # ── Step 4: Set final boxes ───────────────────────────────────────────────
    MEDIA = RectangleObject([0, 0, DOC_W, DOC_H])
    TRIM  = RectangleObject([bx0 + BL, by0 + BL, bx1 - BL, by1 - BL])
    tmpl.mediabox = MEDIA
    tmpl.bleedbox = MEDIA
    tmpl.trimbox  = TRIM

    writer = PdfWriter()
    writer.add_page(tmpl)
    with open(out_path, "wb") as f:
        writer.write(f)

    print(f"  Cover saved → {out_path}")
    print(f"  Final size: {DOC_W/72:.4f}\" × {DOC_H/72:.4f}\"")


# ── Interior ─────────────────────────────────────────────────────────────────

def make_interior(source_pdf: str,
                  trim_w: float, trim_h: float,
                  bleed: float,
                  out_path: str):
    """
    All pages except page 0, scaled to trim size, with 0.125" bleed on
    3 edges (right/top/bottom) and 0" on the spine (left).
    All pages identical size: (trim_w + bleed) × (trim_h + 2*bleed).
    """
    TW  = pts(trim_w)
    TH  = pts(trim_h)
    BL  = pts(bleed)
    PW  = TW + BL          # page width  (spine on left, no left bleed)
    PH  = TH + 2 * BL      # page height

    reader = PdfReader(source_pdf)
    writer = PdfWriter()

    # Shared transform: same for every interior page
    stb    = reader.pages[0].trimbox   # source trim reference
    src_tl = float(stb.left)
    src_tb = float(stb.bottom)
    src_tw = float(stb.width)
    src_th = float(stb.height)
    sx     = TW / src_tw
    sy     = TH / src_th
    x_off  = src_tl           # spine at x=0 (no left bleed)
    y_off  = src_tb - BL      # bottom bleed → y=0
    xform  = Transformation((sx, 0, 0, sy, -sx * x_off, -sy * y_off))

    MEDIA = RectangleObject([0, 0, PW, PH])
    TRIM  = RectangleObject([0, BL, TW, TH + BL])

    for page in reader.pages[1:-1]:   # skip first (front cover) and last (back cover)
        page.add_transformation(xform)
        page.mediabox = RectangleObject(list(MEDIA))
        page.bleedbox = RectangleObject(list(MEDIA))
        page.trimbox  = RectangleObject(list(TRIM))
        writer.add_page(page)

    if reader.metadata:
        writer.add_metadata(reader.metadata)

    with open(out_path, "wb") as f:
        writer.write(f)

    n = len(reader.pages) - 2
    print(f"  Interior saved → {out_path}")
    print(f"  {n} pages @ {PW/72:.4f}\" × {PH/72:.4f}\"  "
          f"(trim {TW/72:.3f}\" × {TH/72:.3f}\", bleed R/T/B={bleed}\")")


# ── PDF/X-1a ─────────────────────────────────────────────────────────────────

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


# ── CLI ───────────────────────────────────────────────────────────────────────

def parse_trim(s: str):
    parts = s.lower().replace("x", " ").replace(",", " ").split()
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(f"Trim must be WxH, e.g. 7x10 (got '{s}')")
    return float(parts[0]), float(parts[1])


def main():
    p = argparse.ArgumentParser(
        description="Prep a PDF for DriveThruRPG print-on-demand.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("source",          help="Source PDF (page 1 = cover)")
    p.add_argument("--trim",          default="7x10",  help="Trim size WxH in inches (default: 7x10)")
    p.add_argument("--cover-template", default=None,   help="DriveThruRPG cover template PDF")
    p.add_argument("--spine",         type=float, default=0.083, help="Spine width in inches (default: 0.083)")
    p.add_argument("--bleed",         type=float, default=0.125, help="Bleed in inches (default: 0.125)")
    p.add_argument("--out-dir",       default=None,   help="Output directory (default: next to source)")
    p.add_argument("--prefix",        default=None,   help="Output filename prefix")
    p.add_argument("--cover-only",    action="store_true")
    p.add_argument("--interior-only", action="store_true")
    p.add_argument("--pdfx",          action="store_true", help="Convert output files to PDF/X-1a via Ghostscript")
    args = p.parse_args()

    trim_w, trim_h = parse_trim(args.trim)
    src  = Path(args.source)
    odir = Path(args.out_dir) if args.out_dir else src.parent
    odir.mkdir(parents=True, exist_ok=True)
    pfx  = args.prefix or src.stem

    print(f"\n{'='*60}")
    print(f"Source   : {src}")
    print(f"Trim     : {trim_w}\" × {trim_h}\"")
    print(f"Bleed    : {args.bleed}\"")
    print(f"Spine    : {args.spine}\"")
    print(f"Output   : {odir}/")
    print(f"{'='*60}")

    if not args.interior_only:
        if not args.cover_template:
            print("\nWARNING: No --cover-template supplied. Producing standalone cover (no template overlay).")
        print("\n[Cover]")
        cvr_path = odir / f"{pfx}_COVER.pdf"
        if args.cover_template:
            make_cover(str(src), args.cover_template,
                       trim_w, trim_h, args.spine, args.bleed, str(cvr_path))
        else:
            _make_cover_standalone(str(src), trim_w, trim_h, args.bleed, str(cvr_path))

    if not args.cover_only:
        print("\n[Interior]")
        int_path = odir / f"{pfx}_INTERIOR.pdf"
        make_interior(str(src), trim_w, trim_h, args.bleed, str(int_path))

    if args.pdfx:
        print("\n[PDF/X-1a Conversion]")
        if not args.interior_only:
            convert_to_pdfx(str(cvr_path))
        if not args.cover_only:
            convert_to_pdfx(str(int_path))

    print("\nDone.\n")


def _make_cover_standalone(source_pdf, trim_w, trim_h, bleed, out_path):
    """Fallback: single-page cover with bleed on all 4 edges."""
    TW = pts(trim_w)
    TH = pts(trim_h)
    BL = pts(bleed)
    PW = TW + 2 * BL
    PH = TH + 2 * BL
    reader = PdfReader(source_pdf)
    page   = reader.pages[0]
    stb    = page.trimbox
    sx     = TW / float(stb.width)
    sy     = TH / float(stb.height)
    xform  = Transformation((sx, 0, 0, sy,
                              -sx * (float(stb.left) - BL),
                              -sy * (float(stb.bottom) - BL)))
    page.add_transformation(xform)
    MEDIA = RectangleObject([0, 0, PW, PH])
    page.mediabox = MEDIA
    page.bleedbox = MEDIA
    page.trimbox  = RectangleObject([BL, BL, BL + TW, BL + TH])
    w = PdfWriter()
    w.add_page(page)
    with open(out_path, "wb") as f:
        w.write(f)
    print(f"  Cover saved → {out_path}  ({PW/72:.4f}\" × {PH/72:.4f}\")")


if __name__ == "__main__":
    main()