"""Page sizes and placement on blank PDFs made here. Nothing needs poppler or Ghostscript."""

import pytest
from pypdf import PdfReader, PdfWriter

from print_tools import pod_prep

IN = 72.0


def blank(path, pages, width=6 * IN, height=9 * IN):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=width, height=height)
    with path.open("wb") as f:
        writer.write(f)
    return str(path)


def box(rectangle):
    return [float(v) for v in rectangle]


def test_reads_a_trim_size():
    assert pod_prep.parse_trim("7x10") == (7.0, 10.0)
    assert pod_prep.parse_trim("8.5X11") == (8.5, 11.0)
    with pytest.raises(pod_prep.argparse.ArgumentTypeError):
        pod_prep.parse_trim("7")


def test_interior_drops_both_covers_and_bleeds_on_three_edges(tmp_path):
    out = tmp_path / "interior.pdf"
    pod_prep.make_interior(blank(tmp_path / "book.pdf", 5), 7, 10, 0.125, str(out))
    pages = PdfReader(out).pages
    assert len(pages) == 3
    for page in pages:
        assert box(page.mediabox) == [0, 0, 7.125 * IN, 10.25 * IN]  # no bleed on the spine side
        assert box(page.trimbox) == [0, 0.125 * IN, 7 * IN, 10.125 * IN]


def test_standalone_cover_bleeds_on_all_four_edges(tmp_path):
    out = tmp_path / "cover.pdf"
    pod_prep._make_cover_standalone(blank(tmp_path / "book.pdf", 1), 7, 10, 0.125, str(out))
    [page] = PdfReader(out).pages
    assert box(page.mediabox) == [0, 0, 7.25 * IN, 10.25 * IN]
    assert box(page.trimbox) == [0.125 * IN, 0.125 * IN, 7.125 * IN, 10.125 * IN]


def test_places_the_source_trim_at_the_target_position(tmp_path):
    page = PdfReader(blank(tmp_path / "book.pdf", 1)).pages[0]
    a, _, _, d, e, f = pod_prep.build_page_transform(
        page, 7 * IN, 10 * IN, 9, place_x=100, place_y=50, left_bleed=True
    ).ctm
    assert (a, d) == (pytest.approx(7 / 6), pytest.approx(10 / 9))
    assert (e, f) == (pytest.approx(100 + 9 * a), pytest.approx(50 + 9 * d))
    no_left = pod_prep.build_page_transform(page, 7 * IN, 10 * IN, 9, place_x=100, place_y=50, left_bleed=False).ctm
    assert no_left[4] == pytest.approx(100)


def test_template_cover_takes_its_trim_box_from_the_bleed_zone(tmp_path, monkeypatch):
    zone = (36.0, 36.0, 36.0 + 14.35 * IN, 36.0 + 10.25 * IN)
    # Finding the zone needs poppler to draw the template, so it is given here.
    monkeypatch.setattr(pod_prep, "detect_bleed_zone", lambda template: zone)
    template = blank(tmp_path / "template.pdf", 1, width=16 * IN, height=12 * IN)
    out = tmp_path / "cover.pdf"
    pod_prep.make_cover(blank(tmp_path / "book.pdf", 2), template, 7, 10, 0.1, 0.125, str(out))
    [page] = PdfReader(out).pages
    assert box(page.mediabox) == [0, 0, 16 * IN, 12 * IN]
    assert box(page.trimbox) == pytest.approx([zone[0] + 9, zone[1] + 9, zone[2] - 9, zone[3] - 9])
