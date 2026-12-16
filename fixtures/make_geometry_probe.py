"""Build a probe PDF: known black squares, varied rotation + CropBox offsets."""
import sys
from reportlab.pdfgen import canvas
from reportlab.lib.colors import black
import pikepdf

OUT = sys.argv[1] if len(sys.argv) > 1 else "fixtures/geometry_probe.pdf"
PW, PH = 612.0, 792.0          # full MediaBox (US Letter)
CROP = (36.0, 48.0, 576.0, 744.0)   # x0,y0,x1,y1 -> 540 x 696 displayed
MARK = 24.0                     # square side, points

# Marker positions in PDF user space (bottom-left origin), chosen to sit
# just inside the CropBox corners so rotation is unambiguous.
MARKS = {
    "tl": (CROP[0] + 10,            CROP[3] - 10 - MARK),
    "tr": (CROP[2] - 10 - MARK,     CROP[3] - 10 - MARK),
    "bl": (CROP[0] + 10,            CROP[1] + 10),
}

def build(path):
    c = canvas.Canvas(path, pagesize=(PW, PH))
    for rot in (0, 90, 180, 270):
        c.setFillColor(black)
        for name, (x, y) in MARKS.items():
            c.rect(x, y, MARK, MARK, stroke=0, fill=1)
        # a line of text at a known baseline, for font-size checks later
        c.setFont("Helvetica", 11)
        c.drawString(CROP[0] + 60, CROP[1] + 200, f"rotate={rot} body text 11pt")
        c.setFont("Helvetica", 6.5)
        c.drawString(CROP[0] + 60, CROP[1] + 180, "small 6.5pt passage")
        c.showPage()
    c.save()

    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        for i, rot in enumerate((0, 90, 180, 270)):
            pg = pdf.pages[i]
            pg.CropBox = pikepdf.Array([*CROP])
            pg.Rotate = rot
        # page labels: i, ii, 1, 2  (Roman prelims then Arabic)
        pdf.Root.PageLabels = pikepdf.Dictionary(
            Nums=pikepdf.Array([
                0, pikepdf.Dictionary(S=pikepdf.Name("/r")),
                2, pikepdf.Dictionary(S=pikepdf.Name("/D"), St=1),
            ])
        )
        pdf.save(path + ".tmp")
    import os; os.replace(path + ".tmp", path)
    print("wrote", path)

if __name__ == "__main__":
    build(OUT)
