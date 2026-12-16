"""Coordinate alignment: the single most load-bearing property of this tool.

A finding's rectangle is computed once, stored once, and then drawn over a
raster at whatever zoom the user chooses and written into exported crops.  If
the transform is wrong anywhere, every overlay lies.  These tests therefore
compare computed canonical rectangles against the ACTUAL INK in the rendered
bitmap, at more than one zoom, on cropped and rotated pages.
"""
from __future__ import annotations

import os
import subprocess
import sys

import numpy as np
import pypdfium2 as pdfium
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from inspector.geometry import box_to_canonical, canonical_to_page, read_geometry, scale_rect

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                       "fixtures", "geometry_probe.pdf")


@pytest.fixture(scope="module")
def probe_pdf():
    path = os.path.abspath(FIXTURE)
    if not os.path.exists(path):
        subprocess.run([sys.executable, "fixtures/make_geometry_probe.py", path],
                       check=True, cwd=os.path.join(os.path.dirname(path), ".."))
    return path


def ink_bbox(img, threshold=128):
    """Bounding box of dark pixels in a rendered page, in render pixels."""
    a = np.asarray(img.convert("L"))
    ys, xs = np.where(a < threshold)
    if len(xs) == 0:
        return None
    return (float(xs.min()), float(ys.min()), float(xs.max()) + 1, float(ys.max()) + 1)


def filled_boxes(page):
    """Canonical rects of filled path objects (the probe's marker squares)."""
    geom = read_geometry(page, 0)
    out = []
    for obj in page.get_objects():
        if obj.type != pdfium.raw.FPDF_PAGEOBJ_PATH:
            continue
        l, b, r, t = obj.get_bounds()
        w, h = r - l, t - b
        if 20 < w < 30 and 20 < h < 30:          # the 24pt marker squares
            out.append(box_to_canonical(page, l, r, b, t, geom))
    return geom, out


@pytest.mark.parametrize("page_index,expected_rotation", [(0, 0), (1, 90), (2, 180), (3, 270)])
def test_canonical_rects_match_rendered_ink(probe_pdf, page_index, expected_rotation):
    pdf = pdfium.PdfDocument(probe_pdf)
    page = pdf[page_index]
    geom, rects = filled_boxes(page)

    assert geom.rotation == expected_rotation
    assert geom.supported, geom.note
    assert len(rects) == 3, f"expected 3 marker squares, found {len(rects)}"

    # The union of the markers must agree with the ink in the raster, at every
    # zoom we care about.  Text is also ink, so we compare against the union of
    # markers AND text by checking each marker individually instead.
    for scale in (1.0, 2.0, 3.0):
        bitmap = page.render(scale=scale)
        img = bitmap.to_pil()
        assert img.size == (round(geom.width * scale), round(geom.height * scale))

        arr = np.asarray(img.convert("L"))
        for rect in rects:
            x0, y0, x1, y1 = scale_rect(rect, scale)
            # The marker is solid black: its centre must be dark...
            cx, cy = int((x0 + x1) / 2), int((y0 + y1) / 2)
            assert arr[cy, cx] < 64, (
                f"page {page_index} rot {expected_rotation} scale {scale}: "
                f"canonical rect centre ({cx},{cy}) is not on ink")
            # ...and a band just outside it must be clear, proving the rect is
            # not merely overlapping some larger dark region.
            pad = max(3, int(4 * scale))
            oy = int(y0) - pad
            if 0 <= oy < arr.shape[0]:
                strip = arr[oy, int(x0):int(x1)]
                assert strip.min() > 192, (
                    f"page {page_index} rot {expected_rotation} scale {scale}: "
                    f"ink found {pad}px above the rect; rect is misplaced")


@pytest.mark.parametrize("page_index", [0, 1, 2, 3])
def test_inverse_transform_round_trips(probe_pdf, page_index):
    """User selections are made in canonical space and must map back exactly."""
    pdf = pdfium.PdfDocument(probe_pdf)
    page = pdf[page_index]
    geom = read_geometry(page, page_index)

    for cx, cy in [(0, 0), (geom.width, 0), (0, geom.height),
                   (geom.width / 2, geom.height / 3), (geom.width, geom.height)]:
        px, py = canonical_to_page(page, cx, cy, geom)
        from inspector.geometry import page_to_canonical
        rx, ry = page_to_canonical(page, px, py, geom)
        assert abs(rx - cx) <= 1.0 and abs(ry - cy) <= 1.0, (
            f"page {page_index}: canonical ({cx},{cy}) -> pdf ({px:.1f},{py:.1f}) "
            f"-> canonical ({rx},{ry}); round trip lost the point")


def test_displayed_size_reflects_crop_and_rotation(probe_pdf):
    """CropBox 540x696 must appear as 540x696 upright and 696x540 on its side."""
    pdf = pdfium.PdfDocument(probe_pdf)
    sizes = []
    for i in range(len(pdf)):
        g = read_geometry(pdf[i], i)
        sizes.append((g.rotation, round(g.width), round(g.height)))
    assert sizes == [(0, 540, 696), (90, 696, 540), (180, 540, 696), (270, 696, 540)]
