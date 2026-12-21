"""Print pipeline (ADR-005): PDF/X-4 structure, vector text, CMYK, and preflight checks. Offline: fonts come from
the Vera TTF that ships with ReportLab instead of Google Fonts."""
import io
import sys
from pathlib import Path

import pikepdf
import pytest
import reportlab
from PIL import Image, ImageDraw
from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import preflight  # noqa: E402
import print_pdf as P  # noqa: E402

VERA = Path(reportlab.__file__).parent / "fonts"
PX = 96 / 25.4


def vera(family, weight, italic):
    return VERA / ("VeraBd.ttf" if weight >= 700 else "Vera.ttf")


def job(colour="cmyk", bleed=3, runs=None, w=148, h=210, **kw):
    css_w, css_h = (w + 2 * bleed) * PX, (h + 2 * bleed) * PX
    base = {"width_mm": w, "height_mm": h, "bleed_mm": bleed, "safe_mm": 5, "colour": colour, "art_dpi": 150,
            "css_w": css_w, "css_h": css_h, "title": "Spring Fair", "marks": True,
            "runs": runs if runs is not None else [
                {"t": "SPRING", "x": 60, "y": 80, "w": 230, "h": 60, "base": 128, "size": 48, "font": "Inter",
                 "weight": 800, "colour": "#111111", "el": "title"},
                {"t": "Fair", "x": 300, "y": 80, "w": 110, "h": 60, "base": 128, "size": 48, "font": "Inter",
                 "weight": 800, "colour": "#d62828", "el": "title"},
                {"t": "Saturday", "x": 60, "y": 200, "w": 90, "h": 22, "base": 217, "size": 16, "font": "Inter",
                 "weight": 400, "colour": "#111111", "el": "when"}]}
    base.update(kw)
    return base


def art_for(j, colour=(250, 236, 200)):
    s = 150 / 96
    return Image.new("RGB", (round(j["css_w"] * s), round(j["css_h"] * s)), colour)


def test_cmyk_pdf_has_pdfx4_structure():
    j = job()
    pdf, info = P.build_pdf(j, art_for(j), resolver=vera)
    doc = pikepdf.open(io.BytesIO(pdf))
    page = doc.pages[0]
    slug = 3 + P.SLUG_MM
    mb = [float(v) for v in page.MediaBox]
    assert mb[2] == pytest.approx((148 + 2 * slug) * P.MM, abs=0.05) and mb[3] == pytest.approx((210 + 2 * slug) * P.MM, abs=0.05)
    tb = [float(v) for v in page.TrimBox]
    bb = [float(v) for v in page.BleedBox]
    assert tb[2] - tb[0] == pytest.approx(148 * P.MM, abs=0.05) and tb[3] - tb[1] == pytest.approx(210 * P.MM, abs=0.05)
    assert bb[0] == pytest.approx(tb[0] - 3 * P.MM, abs=0.05) and bb[3] == pytest.approx(tb[3] + 3 * P.MM, abs=0.05)
    oi = doc.Root.OutputIntents[0]
    assert oi.S == "/GTS_PDFX" and str(oi.OutputConditionIdentifier) == "FOGRA39"
    assert int(oi.DestOutputProfile.N) == 4 and len(oi.DestOutputProfile.read_bytes()) > 100000
    meta = doc.open_metadata()
    assert meta.get("pdfxid:GTS_PDFXVersion") == "PDF/X-4" and meta.get("pdf:Trapped") == "False"
    assert str(doc.docinfo["/Trapped"]) == "/False" and doc.pdf_version >= "1.6"
    assert info["runs"] == 3


def test_cmyk_pdf_art_is_cmyk_and_text_is_vector_and_embedded():
    j = job()
    pdf, _ = P.build_pdf(j, art_for(j), resolver=vera)
    doc = pikepdf.open(io.BytesIO(pdf))
    page = doc.pages[0]
    imgs = list(page.get_images().values())
    assert len(imgs) == 1 and imgs[0].ColorSpace == "/DeviceCMYK"
    fonts = page.Resources.Font
    assert len(fonts) >= 2
    for name in fonts.keys():
        fd = fonts[name].get("/FontDescriptor")
        assert fd is not None and ("/FontFile2" in fd or "/FontFile3" in fd or "/FontFile" in fd), name
    text = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    assert "SPRING" in text and "Fair" in text and "Saturday" in text
    content = page.Contents.read_bytes() if not isinstance(page.Contents, pikepdf.Array) else b"".join(
        c.read_bytes() for c in page.Contents)
    assert b"0 0 0 1 k" in content                   # near-black text is K-only
    assert b"/All" in pdf or b"All" in content      # crop marks in the registration colour (Separation /All)


def test_cmyk_art_colours_survive_the_round_trip():
    j = job(runs=[])
    pdf, _ = P.build_pdf(j, art_for(j, (214, 40, 40)), resolver=vera)
    doc = pikepdf.open(io.BytesIO(pdf))
    from pikepdf import PdfImage
    im = PdfImage(list(doc.pages[0].get_images().values())[0]).as_pil_image()
    c, m, y, k = im.getpixel((im.width // 2, im.height // 2))
    assert m > 200 and y > 180 and c < 60, (c, m, y, k)     # still red, not inverted


def test_rgb_pdf_is_plain_with_boxes():
    j = job(colour="rgb")
    pdf, info = P.build_pdf(j, art_for(j), resolver=vera)
    doc = pikepdf.open(io.BytesIO(pdf))
    assert "/OutputIntents" not in doc.Root and "/TrimBox" in doc.pages[0]
    assert list(doc.pages[0].get_images().values())[0].ColorSpace == "/DeviceRGB" and info["colour"] == "rgb"


def test_missing_font_raises_for_raster_fallback():
    j = job()
    with pytest.raises(P.FontUnavailable):
        P.build_pdf(j, art_for(j), resolver=lambda f, w, i: None)


def test_text_cmyk_rules():
    assert P.text_cmyk((10, 12, 15)) == (0.0, 0.0, 0.0, 1.0)
    c, m, y, k = P.text_cmyk((214, 40, 40))
    assert m > 0.7 and y > 0.6 and k < 0.2


def test_preflight_clean_design_is_ready_or_check():
    j = job(colour="rgb", art_dpi=300)
    r = preflight.run(j, art_for(j, (250, 250, 245)))
    assert r["errors"] == 0, r


def test_preflight_finds_the_problems():
    runs = [{"t": "Tiny", "x": 100, "y": 300, "w": 30, "h": 8, "base": 306, "size": 6, "font": "Inter", "weight": 400,
             "colour": "#111111", "el": "footer"},
            {"t": "Edge", "x": -20, "y": 100, "w": 80, "h": 30, "base": 124, "size": 24, "font": "Inter", "weight": 700,
             "colour": "#111111", "el": "title"},
            {"t": "Faint", "x": 100, "y": 400, "w": 60, "h": 22, "base": 417, "size": 16, "font": "Inter", "weight": 400,
             "colour": "#bbbbbb", "el": "venue"}]
    j = job(colour="cmyk", bleed=0, runs=runs, art_dpi=96,
            images=[{"el": "background", "nat_w": 300, "nat_h": 400, "w": job(bleed=0)["css_w"], "h": job(bleed=0)["css_h"]}],
            raster_text=[{"el": "tagline", "reason": "glow effect"}])
    art = art_for(j, (240, 240, 240))
    r = preflight.run(j, art, P.art_to_cmyk(art))
    codes = {(i["code"], i.get("el")) for i in r["items"]}
    assert ("no-bleed", None) in codes
    assert ("text-tiny", "footer") in codes
    assert ("text-trim", "title") in codes
    assert ("contrast", "venue") in codes
    assert ("image-dpi", "background") in codes
    assert ("art-dpi", None) in codes
    assert ("raster-text", None) in codes and ("cmyk", None) in codes
    assert r["status"] == "fix"


def test_preflight_contrast_uses_the_real_background():
    # white text on a dark photo-like band passes even though the page colour is light
    j = job(colour="rgb", art_dpi=150, runs=[{"t": "Night", "x": 100, "y": 100, "w": 120, "h": 40, "base": 132, "size": 32,
                                               "font": "Inter", "weight": 700, "colour": "#ffffff", "el": "title"}])
    art = art_for(j, (245, 245, 245))
    ImageDraw.Draw(art).rectangle([0, 0, art.width, 300], fill=(20, 20, 60))
    r = preflight.run(j, art)
    assert not any(i["code"] == "contrast" for i in r["items"]), r["items"]


def test_preflight_judges_the_export_dpi_not_the_check_snapshot():
    j = job(colour="rgb", art_dpi=150, export_dpi=300)
    r = preflight.run(j, art_for(j))
    assert not any(i["code"] == "art-dpi" for i in r["items"])


def test_target_dpi_by_size():
    assert preflight.target_dpi(210, 297) == 300
    assert preflight.target_dpi(594, 841) == 200
    assert preflight.target_dpi(850, 2000) == 120


def _api_job(**kw):
    import base64
    j = job(**kw)
    buf = io.BytesIO()
    art_for(j).save(buf, "JPEG")
    j["art"] = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    return j


def test_print_endpoints(monkeypatch):
    import base64
    from fastapi.testclient import TestClient
    import main
    monkeypatch.setattr(P, "google_font", vera)
    monkeypatch.setattr(P.build_pdf, "__defaults__", (vera,))
    client = TestClient(main.app)
    r = client.post("/print/preflight", json=_api_job())
    assert r.status_code == 200 and r.json()["status"] in ("ready", "check", "fix")
    r = client.post("/print/pdf", json=_api_job())
    assert r.status_code == 200, r.text
    body = r.json()
    assert base64.b64decode(body["pdf"])[:5] == b"%PDF-" and body["info"]["colour"] == "cmyk" and "items" in body["preflight"]
    monkeypatch.setattr(P.build_pdf, "__defaults__", (lambda f, w, i: None,))
    r = client.post("/print/pdf", json=_api_job())
    assert r.status_code == 422 and r.json()["error"] == "font_unavailable"
    assert client.post("/print/pdf", json={**_api_job(), "art": "not an image"}).status_code == 400
