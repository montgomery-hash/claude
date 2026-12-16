"""Canonical page geometry and coordinate transforms.

CANONICAL SPACE (the single convention used everywhere in this application):

    Points measured from the TOP-LEFT corner of the DISPLAYED page, with y
    increasing downwards.  The "displayed" page is the page after its CropBox
    has been applied and its /Rotate value honoured -- that is, exactly what
    the reader sees, and exactly what PDFium rasterises at scale 1.0.

Every stored finding, every overlay rectangle, every exported crop and every
user selection is expressed in canonical points.  Conversions to and from the
PDF engine's own spaces live in this module and nowhere else.

Why this convention: a canonical rectangle multiplied by a zoom factor gives
render pixels directly, with no rotation or offset arithmetic at display time,
so an overlay cannot drift from the ink it describes as the user zooms.
"""

from __future__ import annotations

import ctypes
import math
from dataclasses import dataclass

import pypdfium2.raw as C


@dataclass(frozen=True)
class PageGeometry:
    """Immutable description of one page's display geometry."""

    index: int               # 0-based internal page index
    rotation: int            # 0, 90, 180 or 270 (degrees clockwise for display)
    media: tuple             # MediaBox in PDF user space (x0, y0, x1, y1)
    crop: tuple              # CropBox in PDF user space (x0, y0, x1, y1)
    width: float             # canonical (displayed) width in points
    height: float            # canonical (displayed) height in points
    supported: bool          # False when the geometry is one we will not guess at
    note: str = ""           # why, when unsupported

    @property
    def area(self) -> float:
        return self.width * self.height

    def contains(self, x: float, y: float) -> bool:
        return 0.0 <= x <= self.width and 0.0 <= y <= self.height


def read_geometry(page, index: int) -> PageGeometry:
    """Build a PageGeometry from a pypdfium2 page.

    PDFium's own ``get_size`` already returns the displayed size with CropBox
    and rotation applied, so it is the authority for canonical dimensions.
    """
    rotation = (page.get_rotation() or 0) % 360
    try:
        media = tuple(float(v) for v in page.get_mediabox())
    except Exception:
        media = (0.0, 0.0, 612.0, 792.0)
    try:
        crop = tuple(float(v) for v in (page.get_cropbox() or media))
    except Exception:
        crop = media

    w, h = page.get_size()
    supported = rotation in (0, 90, 180, 270) and w > 0 and h > 0
    note = "" if supported else f"unsupported page rotation or zero extent ({rotation}, {w}x{h})"

    return PageGeometry(
        index=index,
        rotation=rotation,
        media=media,
        crop=crop,
        width=float(w),
        height=float(h),
        supported=supported,
        note=note,
    )


# ---------------------------------------------------------------------------
# PDF user space  <->  canonical space
# ---------------------------------------------------------------------------
#
# PDFium exposes FPDF_PageToDevice, which maps a PDF user-space point onto a
# device rectangle, applying CropBox and rotation exactly as the renderer does.
# Using it (rather than reimplementing the transform) guarantees that overlays
# agree with the raster by construction.


def page_to_canonical(page, x: float, y: float, geom: PageGeometry) -> tuple[float, float]:
    """Map a PDF user-space point to canonical points."""
    dx, dy = ctypes.c_int(), ctypes.c_int()
    # Device rect is the full displayed page at scale 1, in integer points.
    ok = C.FPDF_PageToDevice(
        page.raw, 0, 0,
        int(round(geom.width)), int(round(geom.height)),
        0,  # view rotation: PDFium already honours /Rotate when rendering,
            # so passing the page rotation here would apply it twice.
        ctypes.c_double(x), ctypes.c_double(y),
        ctypes.byref(dx), ctypes.byref(dy),
    )
    if not ok:
        raise ValueError("PDFium refused the page-to-device transform")
    return float(dx.value), float(dy.value)


def canonical_to_page(page, cx: float, cy: float, geom: PageGeometry) -> tuple[float, float]:
    """Map a canonical point back to PDF user space (for user selections)."""
    px, py = ctypes.c_double(), ctypes.c_double()
    ok = C.FPDF_DeviceToPage(
        page.raw, 0, 0,
        int(round(geom.width)), int(round(geom.height)),
        0,  # see page_to_canonical: view rotation must stay zero.
        int(round(cx)), int(round(cy)),
        ctypes.byref(px), ctypes.byref(py),
    )
    if not ok:
        raise ValueError("PDFium refused the device-to-page transform")
    return float(px.value), float(py.value)


def box_to_canonical(page, left: float, right: float, bottom: float, top: float,
                     geom: PageGeometry) -> tuple[float, float, float, float]:
    """Map a PDF user-space box (l, r, b, t) to a canonical rect (x0, y0, x1, y1).

    All four corners are transformed and re-bounded, so the result is correct
    under rotation rather than assuming the axis order survives it.
    """
    pts = [
        page_to_canonical(page, left, bottom, geom),
        page_to_canonical(page, right, bottom, geom),
        page_to_canonical(page, right, top, geom),
        page_to_canonical(page, left, top, geom),
    ]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def scale_rect(rect: tuple, scale: float) -> tuple:
    """Canonical rect -> render-pixel rect at the given zoom."""
    return tuple(v * scale for v in rect)


def intersect(a: tuple, b: tuple) -> tuple | None:
    x0 = max(a[0], b[0]); y0 = max(a[1], b[1])
    x1 = min(a[2], b[2]); y1 = min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def area(rect: tuple) -> float:
    return max(0.0, rect[2] - rect[0]) * max(0.0, rect[3] - rect[1])


def overlap_fraction(inner: tuple, outer: tuple) -> float:
    """Fraction of `inner` that lies inside `outer` (0.0 - 1.0).

    Used instead of bare intersection tests: §103 of the specification is
    explicit that a bounding-box touch does not establish a defect.
    """
    a = area(inner)
    if a <= 0:
        return 0.0
    hit = intersect(inner, outer)
    return (area(hit) / a) if hit else 0.0
