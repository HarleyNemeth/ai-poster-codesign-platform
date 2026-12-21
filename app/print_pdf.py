"""Print-ready PDF builder (ADR-005).

The browser sends a *print snapshot* of the design:
  - the art layer: everything except the vectorisable text, rasterised at the export DPI (text made transparent);
  - text runs: one per word, with its box, baseline, font, weight, size and colour in CSS px from the bleed corner.
This module draws the art layer and then the text as real, embedded vector type on top, so text stays sharp at any
size and can be searched/edited in prepress. In CMYK mode colours go sRGB -> FOGRA39 (LittleCMS via Pillow ImageCms),
near-black text is printed as K-only, crop marks use the registration colour, and the file gets the PDF/X-4
structure (TrimBox/BleedBox, an OutputIntent with the embedded profile, XMP identification). veraPDF can't validate
PDF/X, so tests/test_print_pdf.py checks that structure directly.

Licences: ReportLab (BSD), pikepdf (MPL-2.0), Pillow/LittleCMS (MIT-style); fonts are Google Fonts (OFL/Apache,
embedding allowed); ICC profiles from CTAN colorprofiles (see app/icc/README.md).
"""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import os
import re
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageCms

HERE = Path(__file__).parent
ICC_DIR = HERE / "icc"
FOGRA39 = ICC_DIR / "FOGRA39L_coated.icc"
SRGB = ICC_DIR / "sRGB.icc"
MM = 72 / 25.4                                   # PDF points per millimetre
SLUG_MM = 8                                      # room outside the bleed for crop marks and the info line
FONT_CACHE = Path(os.getenv("PRINT_FONT_CACHE") or (Path(tempfile.gettempdir()) / "pcd-fonts"))
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_lock = threading.Lock()


class FontUnavailable(Exception):
    """A font the design uses couldn't be fetched for embedding (the caller falls back to a raster PDF)."""


# ---------- fonts ----------

def _catalog_fonts() -> Dict[str, dict]:
    try:
        return json.loads((HERE / "static" / "catalog.json").read_text(encoding="utf-8")).get("fonts", {})
    except (OSError, ValueError):
        return {}


CATALOG_FONTS = _catalog_fonts()


def google_font(family: str, weight: int, italic: bool) -> Optional[Path]:
    """Fetch a static TTF of a catalogue font from Google Fonts (cached on disk). None if unavailable."""
    if family not in CATALOG_FONTS:
        return None
    import httpx
    FONT_CACHE.mkdir(parents=True, exist_ok=True)
    have = sorted(int(w) for w in str(CATALOG_FONTS[family].get("weights") or "400").split(";") if w.strip().isdigit())
    order = sorted(have or [400], key=lambda w: (abs(w - weight), -w))       # nearest available weight
    for ital in ([1, 0] if italic else [0]):
        for w in order[:3]:
            name = f"{re.sub(r'[^A-Za-z0-9]', '', family)}-{w}{'i' if ital else ''}.ttf"
            path = FONT_CACHE / name
            if path.exists() and path.stat().st_size > 1000:
                return path
            q = family.replace(" ", "+") + (f":ital,wght@1,{w}" if ital else f":wght@{w}")
            try:
                # a non-browser user agent gets plain TrueType (what ReportLab embeds) instead of WOFF2
                css = httpx.get(f"https://fonts.googleapis.com/css2?family={q}", timeout=10,
                                headers={"User-Agent": "pcd-print/1.0"})
                if css.status_code != 200:
                    continue
                url = re.search(r"url\((https://fonts\.gstatic\.com/[^)]+\.ttf)\)", css.text)
                if not url:
                    continue
                data = httpx.get(url.group(1), timeout=20).content
                if data[:4] not in (b"\x00\x01\x00\x00", b"true"):
                    continue
                tmp = path.with_suffix(".part")
                tmp.write_bytes(data)
                tmp.replace(path)
                return path
            except Exception:
                continue
    return None


FontResolver = Callable[[str, int, bool], Optional[Path]]


class _Fonts:
    def __init__(self, resolver: FontResolver):
        self.resolver = resolver
        self.names: Dict[Tuple[str, int, bool], str] = {}

    def get(self, family: str, weight: int, italic: bool) -> str:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        key = (family, int(weight), bool(italic))
        if key in self.names:
            return self.names[key]
        path = self.resolver(family, int(weight), bool(italic))
        if not path:
            raise FontUnavailable(family)
        name = f"F{abs(hash((str(path),))) % 10**8}"
        with _lock:
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name, str(path)))
        self.names[key] = name
        return name


def _vera() -> str:
    """Embedded font for the info line in the slug (Bitstream Vera ships with ReportLab; permissive licence)."""
    import reportlab
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    with _lock:
        if "PCDVera" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("PCDVera", str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf")))
    return "PCDVera"


# ---------- colour ----------

_transforms: Dict[str, object] = {}


def _rgb_to_cmyk_transform():
    if "t" not in _transforms:
        _transforms["t"] = ImageCms.buildTransform(
            ImageCms.getOpenProfile(str(SRGB)), ImageCms.getOpenProfile(str(FOGRA39)), "RGB", "CMYK",
            renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC, flags=ImageCms.Flags.BLACKPOINTCOMPENSATION)
    return _transforms["t"]


def hex_rgb(h: str) -> Tuple[int, int, int]:
    h = h if _HEX.match(str(h or "")) else "#000000"
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def is_near_black(rgb: Tuple[int, int, int]) -> bool:
    return max(rgb) <= 60 and max(rgb) - min(rgb) <= 24


def text_cmyk(rgb: Tuple[int, int, int]) -> Tuple[float, float, float, float]:
    """CMYK fractions for text. Near-black is K-only so small type isn't blurred by four-plate registration."""
    if is_near_black(rgb):
        return 0.0, 0.0, 0.0, 1.0
    px = ImageCms.applyTransform(Image.new("RGB", (1, 1), rgb), _rgb_to_cmyk_transform()).getpixel((0, 0))
    return tuple(round(v / 255, 4) for v in px)  # type: ignore[return-value]


def art_to_cmyk(img: Image.Image) -> Image.Image:
    return ImageCms.applyTransform(img.convert("RGB"), _rgb_to_cmyk_transform())


def decode_art(data_url: str) -> Image.Image:
    m = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,", data_url or "")
    if not m:
        raise ValueError("art layer must be a PNG/JPEG data URL")
    img = Image.open(io.BytesIO(base64.b64decode(data_url[m.end():], validate=False)))
    img.load()
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        flat = Image.new("RGB", img.size, (255, 255, 255))
        flat.paste(img, mask=img.split()[-1])
        return flat
    return img.convert("RGB")


# ---------- PDF ----------

def build_pdf(job: dict, art: Image.Image, resolver: FontResolver = google_font) -> Tuple[bytes, dict]:
    """Returns (pdf bytes, info). job keys: width_mm, height_mm, bleed_mm, colour ('cmyk'|'rgb'), marks, art_dpi,
    css_w, css_h, runs[{t,x,y,w,h,base,size,font,weight,italic,colour}], title."""
    from reportlab.lib.colors import CMYKColorSep
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.lib.utils import ImageReader

    w, h = float(job["width_mm"]), float(job["height_mm"])
    b = float(job.get("bleed_mm") or 0)
    cmyk = str(job.get("colour") or "cmyk").lower() == "cmyk"
    marks = job.get("marks", True) is not False
    slug = (b + SLUG_MM) if marks else b
    page_w, page_h = (w + 2 * slug) * MM, (h + 2 * slug) * MM
    k = (w + 2 * b) / float(job["css_w"])                       # mm per CSS px of the snapshot
    ox, oy = (slug - b) * MM, (slug - b) * MM                   # bleed corner, in points, from the page's top-left

    buf = io.BytesIO()
    # start on an embedded font: ReportLab otherwise references an unembedded Helvetica, which PDF/X forbids
    c = rl_canvas.Canvas(buf, pagesize=(page_w, page_h), pageCompression=1, initialFontName=_vera(), initialFontSize=6)
    c.setTitle(str(job.get("title") or "Design")[:120])
    c.setCreator("Poster Co-Designer print pipeline")
    c.setProducer("ReportLab + pikepdf")
    trim = (slug * MM, slug * MM, (slug + w) * MM, (slug + h) * MM)
    bleed = (ox, oy, ox + (w + 2 * b) * MM, oy + (h + 2 * b) * MM)
    c.setTrimBox(trim)
    c.setBleedBox(bleed)

    # art layer
    if cmyk:
        img = art_to_cmyk(art)
    else:
        img = art.convert("RGB")
    jpg = io.BytesIO()
    img.save(jpg, "JPEG", quality=94, subsampling=0, dpi=(job.get("art_dpi") or 300,) * 2)
    jpg.seek(0)
    c.drawImage(ImageReader(jpg), bleed[0], page_h - bleed[3], width=bleed[2] - bleed[0], height=bleed[3] - bleed[1])

    # vector text, clipped to the bleed box
    fonts = _Fonts(resolver)
    c.saveState()
    p = c.beginPath()
    p.rect(bleed[0], page_h - bleed[3], bleed[2] - bleed[0], bleed[3] - bleed[1])
    c.clipPath(p, stroke=0, fill=0)
    n_runs, families = 0, set()
    for r in job.get("runs") or []:
        text = str(r.get("t") or "")
        if not text.strip():
            continue
        name = fonts.get(str(r.get("font")), int(r.get("weight") or 400), bool(r.get("italic")))
        families.add(str(r.get("font")))
        size = float(r["size"]) * k * MM
        if size <= 0.5:
            continue
        x = ox + float(r["x"]) * k * MM
        y = page_h - (oy + float(r["base"]) * k * MM)
        rgb = hex_rgb(r.get("colour"))
        if cmyk:
            c.setFillColorCMYK(*text_cmyk(rgb))
        else:
            c.setFillColorRGB(*(v / 255 for v in rgb))
        from reportlab.pdfbase.pdfmetrics import stringWidth
        natural = stringWidth(text, name, size)
        target = float(r.get("w") or 0) * k * MM
        cs = (target - natural) / max(1, len(text)) if target > 0 else 0.0
        cs = max(-0.25 * size, min(0.5 * size, cs))             # match the browser's word width (letter-spacing etc.)
        t = c.beginText(x, y)
        t.setFont(name, size)
        t.setCharSpace(cs)
        t.textOut(text)
        c.drawText(t)
        n_runs += 1
    c.restoreState()

    # crop marks + info line in the slug
    if marks:
        reg = CMYKColorSep(1, 1, 1, 1, spotName="All", density=1) if cmyk else None
        if reg is not None:
            c.setStrokeColor(reg)
        else:
            c.setStrokeColorRGB(0, 0, 0)
        c.setLineWidth(0.25)
        off, ln = (b + 2) * MM, 5 * MM
        for i, (x, y) in enumerate([(trim[0], trim[1]), (trim[2], trim[1]), (trim[0], trim[3]), (trim[2], trim[3])]):
            sx = 1 if i % 2 else -1
            sy = -1 if i < 2 else 1                       # trim[1] is the top edge (y measured from the top)
            yy = page_h - y
            c.line(x + sx * off, yy, x + sx * (off + ln), yy)
            c.line(x, yy - sy * off, x, yy - sy * (off + ln))
        font = _vera()
        if cmyk:
            c.setFillColorCMYK(0, 0, 0, 1)
        else:
            c.setFillColorRGB(0, 0, 0)
        c.setFont(font, 6)
        c.drawString(slug * MM, 3 * MM,
                     f"Trim {w:g} × {h:g} mm · bleed {b:g} mm · art {job.get('art_dpi') or 300} dpi · "
                     f"{'CMYK FOGRA39 · PDF/X-4' if cmyk else 'RGB'} · vector text")
    c.showPage()
    c.save()
    pdf = buf.getvalue()
    if cmyk:
        pdf = make_pdfx4(pdf, str(job.get("title") or "Design"))
    return pdf, {"runs": n_runs, "fonts": sorted(families), "colour": "cmyk" if cmyk else "rgb",
                 "page_mm": [round(w + 2 * slug, 2), round(h + 2 * slug, 2)]}


def make_pdfx4(pdf: bytes, title: str) -> bytes:
    """Add the PDF/X-4 identification: OutputIntent with the embedded FOGRA39 profile, XMP, Trapped, version 1.6."""
    import pikepdf
    src = pikepdf.open(io.BytesIO(pdf))
    icc = src.make_stream(FOGRA39.read_bytes())
    icc.N = 4
    intent = pikepdf.Dictionary(
        Type=pikepdf.Name.OutputIntent, S=pikepdf.Name.GTS_PDFX,
        OutputConditionIdentifier=pikepdf.String("FOGRA39"),
        OutputCondition=pikepdf.String("Offset printing, coated paper (ISO 12647-2:2004 / FOGRA39)"),
        RegistryName=pikepdf.String("http://www.color.org"),
        Info=pikepdf.String("FOGRA39L Coated"), DestOutputProfile=icc)
    src.Root.OutputIntents = pikepdf.Array([intent])
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    with src.open_metadata(set_pikepdf_as_editor=False) as meta:
        meta["dc:title"] = title[:120]
        meta["xmp:CreatorTool"] = "Poster Co-Designer print pipeline"
        meta["xmp:CreateDate"] = now
        meta["xmp:ModifyDate"] = now
        meta["xmp:MetadataDate"] = now
        meta["pdf:Producer"] = "ReportLab + pikepdf"
        meta["pdf:Trapped"] = "False"
        meta["pdfxid:GTS_PDFXVersion"] = "PDF/X-4"
        meta["xmpMM:DocumentID"] = f"uuid:{uuid.uuid4()}"
        meta["xmpMM:VersionID"] = "1"
        meta["xmpMM:RenditionClass"] = "default"
    src.docinfo["/Trapped"] = pikepdf.Name("/False")
    src.docinfo["/GTS_PDFXVersion"] = pikepdf.String("PDF/X-4")
    src.docinfo["/Title"] = pikepdf.String(title[:120])
    out = io.BytesIO()
    src.save(out, min_version="1.6", fix_metadata_version=True)
    return out.getvalue()
