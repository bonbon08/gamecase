"""Druck-PDF in Originalgröße: Inlay auf A4 quer mit Schnitt-/Falzmarken, Disc-Labels auf A4 hoch."""
from __future__ import annotations

import io

from PIL import Image
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm as MM
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rlcanvas

from .render import CaseSpec


def _jpeg(img: Image.Image) -> ImageReader:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=95, dpi=(300, 300))
    buf.seek(0)
    return ImageReader(buf)


def _png(img: Image.Image) -> ImageReader:
    buf = io.BytesIO()
    img.save(buf, "PNG", dpi=(300, 300))
    buf.seek(0)
    return ImageReader(buf)


def _mark(c, x, y, dx, dy, length=5 * MM, offset=1 * MM):
    c.line(x + dx * offset, y + dy * offset, x + dx * (offset + length), y + dy * (offset + length))


def write_pdf(path, title: str, inlay: Image.Image, spec: CaseSpec, discs: list[Image.Image]):
    c = rlcanvas.Canvas(str(path))
    c.setTitle(title)

    # --- Seite 1: Inlay
    pw, ph = landscape(A4)
    c.setPageSize((pw, ph))
    tw, th = spec.total_w * MM, spec.height * MM
    b = spec.bleed * MM
    x0, y0 = (pw - tw) / 2, (ph - th) / 2
    c.drawImage(_jpeg(inlay), x0 - b, y0 - b, tw + 2 * b, th + 2 * b)

    c.setLineWidth(0.25)
    c.setStrokeColorRGB(0, 0, 0)
    for x in (x0, x0 + tw):
        _mark(c, x, y0 - b, 0, -1)
        _mark(c, x, y0 + th + b, 0, 1)
    for y in (y0, y0 + th):
        _mark(c, x0 - b, y, -1, 0)
        _mark(c, x0 + tw + b, y, 1, 0)
    # Falzmarken (gestrichelt) am Rücken
    c.setDash(1.5, 1.5)
    for x in (x0 + spec.panel_w * MM, x0 + (spec.panel_w + spec.spine) * MM):
        _mark(c, x, y0 - b, 0, -1, 4 * MM, 0.5 * MM)
        _mark(c, x, y0 + th + b, 0, 1, 4 * MM, 0.5 * MM)
    c.setDash()
    c.setFont("Helvetica", 7)
    c.setFillColorRGB(0.4, 0.4, 0.4)
    c.drawString(x0 + 10 * MM, 5 * MM, f"{title} – DVD-Inlay {spec.total_w:g} × {spec.height:g} mm "
                             f"(Rücken {spec.spine:g} mm). Drucken mit „Tatsächliche Größe / 100 %“, "
                             f"an den Schnittmarken schneiden.")
    c.showPage()

    # --- Disc-Labels: 2 pro A4-Seite
    if discs:
        pw, ph = A4
        size = 122 * MM
        for i in range(0, len(discs), 2):
            c.setPageSize((pw, ph))
            for j, img in enumerate(discs[i:i + 2]):
                cx, cy = pw / 2, ph * (0.73 if j == 0 else 0.27)
                c.drawImage(_png(img), cx - size / 2, cy - size / 2, size, size, mask="auto")
                c.setLineWidth(0.3)
                c.setStrokeColorRGB(0.6, 0.6, 0.6)
                c.circle(cx, cy, 60 * MM)
            c.setFont("Helvetica", 7)
            c.setFillColorRGB(0.4, 0.4, 0.4)
            c.drawString(15 * MM, 8 * MM, "Disc-Label Ø 120 mm – für bedruckbare Rohlinge (Disc-Druck) "
                                          "oder Etikettenbogen; graue Linie = Außenkante.")
            c.showPage()
    c.save()
